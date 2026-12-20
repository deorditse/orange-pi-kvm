import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.tailscale import TailscaleClient, TailscaleError


class FakeRunner:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        result = self.outputs.pop(0)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(args, 0, stdout=result, stderr="")


class TailscaleClientTests(unittest.TestCase):
    def test_tailnet_name_is_own_active_network_metadata(self):
        data = {'BackendState': 'Running', 'CurrentTailnet': {'Name': '  My Team.  ',
                'MagicDNSSuffix': 'fallback.ts.net'}, 'MagicDNSSuffix': 'legacy.ts.net',
                'Self': {'HostName': 'device-not-network', 'DNSName': 'device.self.ts.net.'},
                'Peer': {'other': {'CurrentTailnet': {'Name': 'peer-not-network'}}}}
        status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
        self.assertEqual(status.get('tailnet_name'), 'My Team')
        for state in ('Stopped', 'NeedsLogin', 'Starting', 'Unknown', 'running', None, {}):
            with self.subTest(state=state):
                data['BackendState'] = state
                self.assertIsNone(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status().get('tailnet_name'))

    def test_tailnet_falls_back_only_to_network_magicdns_suffix(self):
        for tailnet, legacy, expected in (
                ({'MagicDNSSuffix': 'team.ts.net.'}, 'old.ts.net', 'team.ts.net'),
                ({'Name': '', 'MagicDNSSuffix': 'team.ts.net'}, None, 'team.ts.net'),
                (None, 'legacy.tailscale.net.', None),
                ({}, 'legacy.tailscale.net.', None),
                ({'Name': '<bad>', 'MagicDNSSuffix': ''}, 'legacy.tailscale.net.', None),
                ({'Name': None}, '', None), ([], None, None), (42, None, None),
                ('not-a-map', None, None)):
            with self.subTest(tailnet=tailnet, legacy=legacy):
                data = {'BackendState': 'Running', 'CurrentTailnet': tailnet, 'MagicDNSSuffix': legacy,
                        'Self': {'HostName': 'not-tailnet', 'DNSName': 'kvm.not-tailnet.ts.net.'},
                        'Peer': {'p': {'Name': 'not-tailnet', 'MagicDNSSuffix': 'peer.ts.net'}}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertEqual(status['tailnet_name'], expected)
        runner = FakeRunner([json.dumps({'BackendState': 'Running', 'CurrentTailnet': {'Name': 'old'}}),
                             json.dumps({'BackendState': 'Running'}), 'not-json'])
        client = TailscaleClient(runner=runner)
        self.assertEqual(client.status()['tailnet_name'], 'old')
        self.assertIsNone(client.status()['tailnet_name'])
        self.assertIsNone(client.status()['tailnet_name'])

    def test_tailnet_display_metadata_is_bounded_inert_text_not_coerced(self):
        for value in (None, True, 17, [], {}, '', ' ', '.', 'a' * 254,
                      '<script>alert(1)</script>', 'team\x00name', 'team\nname', 'team\u202ename'):
            with self.subTest(value=value):
                data = {'BackendState': 'Running', 'CurrentTailnet': {'Name': value}}
                self.assertIsNone(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()['tailnet_name'])
                data['CurrentTailnet'] = {'MagicDNSSuffix': value}
                self.assertIsNone(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()['tailnet_name'])
                data['CurrentTailnet'] = None
                data['MagicDNSSuffix'] = value
                self.assertIsNone(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()['tailnet_name'])
        for name in ('user@example.com', 'Команда', 'a' * 253):
            with self.subTest(name=name):
                data = {'BackendState': 'Running', 'CurrentTailnet': {'Name': name}}
                self.assertEqual(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()['tailnet_name'], name)
        data = {'BackendState': 'Running', 'CurrentTailnet': {'Name': '<bad>', 'MagicDNSSuffix': 'valid.ts.net.'}}
        self.assertEqual(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()['tailnet_name'], 'valid.ts.net')

    def test_parses_connected_status(self):
        data = {"BackendState": "Running", "TailscaleIPs": ["100.64.0.2"], "Self": {"DNSName": "kvm.tailnet.ts.net."}}
        status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
        self.assertTrue(status["connected"])
        self.assertEqual(status["ips"], ["100.64.0.2"])
        self.assertEqual(status["dns_name"], "kvm.tailnet.ts.net")

    def test_dashboard_uses_own_ipv4_and_identity_not_peer(self):
        data = {
            "BackendState": "Running",
            "TailscaleIPs": ["100.64.0.2"],
            "Self": {"HostName": "orange-pi", "DNSName": "orange-pi.tailnet.ts.net."},
            "Peer": {"other": {"HostName": "other", "TailscaleIPs": ["100.64.0.3"],
                                "DNSName": "other.tailnet.ts.net."}},
        }
        status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
        self.assertEqual(status.get("dashboard_url"), "https://100.64.0.2/")
        self.assertEqual(status.get("device_name"), "orange-pi")

    def test_dashboard_absent_unless_running_with_own_address(self):
        for state in ("Stopped", "NeedsLogin", "Starting", "Unknown", "running"):
            with self.subTest(state=state):
                data = {"BackendState": state, "TailscaleIPs": ["100.64.0.2"]}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertIsNone(status["dashboard_url"])
                self.assertFalse(status["connected"])
        for output in ("not json", subprocess.CalledProcessError(1, ["tailscale"])):
            with self.subTest(output=repr(output)):
                status = TailscaleClient(runner=FakeRunner([output])).status()
                self.assertEqual(status, {"available": False, "connected": False,
                    "state": "unavailable", "ips": [], "own_ips": [], "dns_name": None,
                    "dashboard_url": None, "device_name": None, "tailnet_name": None,
                    "tls": {"ready": False, "domain": None, "expires_at": None,
                            "phase": "waiting", "error": "identity_mismatch"}})
        for ips in ([], ["192.168.0.162"], ["100.63.255.255"], ["100.128.0.0"],
                    ["fd7a:115c:a1e0::1"], ["100.64.0.2:443"], ["100.064.0.2"]):
            with self.subTest(ips=ips):
                data = {"BackendState": "Running", "TailscaleIPs": ips,
                        "Peer": {"other": {"TailscaleIPs": ["100.64.0.3"],
                                           "DNSName": "other.tail.ts.net."}}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertTrue(status["connected"])
                self.assertIsNone(status["dashboard_url"])
                self.assertIsNone(status["device_name"])

    def test_dns_without_activated_certificate_is_not_a_ready_fallback(self):
        for dns in ("orange-pi.tailnet.ts.net.", "Orange-Pi.TailNet.TS.NET", "orange-pi.ts.net"):
            with self.subTest(dns=dns):
                data = {"BackendState": "Running", "TailscaleIPs": ["fd7a:115c:a1e0::1", "192.168.0.162"],
                        "Self": {"DNSName": dns}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertIsNone(status["dashboard_url"])
                self.assertIs(status['tls']['ready'], False)
        data = {"BackendState": "Stopped", "Self": {"DNSName": "orange-pi.tail.ts.net."}}
        self.assertIsNone(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()["dashboard_url"])

    def test_non_object_status_fails_closed(self):
        for data in ([], ["Running"], None, True, 42, "Running"):
            with self.subTest(data=data):
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertEqual(status, {"available": False, "connected": False,
                    "state": "unavailable", "ips": [], "own_ips": [], "dns_name": None,
                    "dashboard_url": None, "device_name": None, "tailnet_name": None,
                    "tls": {"ready": False, "domain": None, "expires_at": None,
                            "phase": "waiting", "error": "identity_mismatch"}})

    def test_malformed_nested_status_fields_are_normalized(self):
        for value in (None, True, 17, "100.64.0.2", ["bad"], {"secret": "do-not-echo"}):
            with self.subTest(field="Self", value=value):
                data = {"BackendState": "Running", "Self": value}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertIsNone(status["dashboard_url"])
                self.assertIsNone(status["device_name"])
                self.assertIsNone(status["dns_name"])
            if not isinstance(value, list):
                with self.subTest(field="TailscaleIPs", value=value):
                    data = {"BackendState": "Running", "TailscaleIPs": value}
                    status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                    self.assertEqual(status["ips"], [])
                    self.assertIsNone(status["dashboard_url"])
            with self.subTest(field="identity", value=value):
                data = {"BackendState": "Running", "Self": {"DNSName": value, "HostName": value}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                if not isinstance(value, str):
                    self.assertIsNone(status["dns_name"])
                    self.assertIsNone(status["device_name"])
                self.assertIsNone(status["dashboard_url"])
        data = {"BackendState": {"secret": "do-not-echo"},
                "TailscaleIPs": [None, True, 1681915906, {}, [], "100.64.0.2"]}
        status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
        self.assertEqual(status["state"], "Unknown")
        self.assertEqual(status["ips"], ["100.64.0.2"])
        self.assertFalse(status["connected"])
        self.assertIsNone(status["dashboard_url"])
        self.assertNotIn("do-not-echo", repr(status))

    def test_dashboard_uses_self_ip_fallback_before_dns(self):
        for top_ips in (None, [], "100.64.0.9", ["192.168.0.162"], ["fd7a:115c:a1e0::1"]):
            with self.subTest(top_ips=top_ips):
                data = {"BackendState": "Running", "TailscaleIPs": top_ips,
                        "Self": {"TailscaleIPs": [None, 1681915906, {}, "100.127.255.255"],
                                 "DNSName": "orange-pi.tail.ts.net."}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertEqual(status["dashboard_url"], "https://100.127.255.255/")
                # Preserve the existing top-level ips public field semantics.
                self.assertEqual(status["ips"], top_ips if isinstance(top_ips, list) else [])
        data = {"BackendState": "Running", "TailscaleIPs": ["100.64.0.0"],
                "Self": {"TailscaleIPs": ["100.64.0.8"]}}
        self.assertEqual(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()["dashboard_url"],
                         "https://100.64.0.0/")
        for self_ips in (None, True, 1681915906, "100.64.0.8", {"100.64.0.8": True}, [1681915906]):
            with self.subTest(self_ips=self_ips):
                data = {"BackendState": "Running", "Self": {"TailscaleIPs": self_ips}}
                self.assertIsNone(TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()["dashboard_url"])

    def test_dashboard_rejects_malicious_or_invalid_dns(self):
        names = ("https://orange-pi.tail.ts.net/", "user@orange-pi.tail.ts.net",
                 "orange-pi.tail.ts.net:443", "orange-pi.tail.ts.net/path",
                 "orange-pi.tail.ts.net?x=1", "orange-pi.tail.ts.net#x",
                 "orange-pi.tail.ts.net.evil.com", "evil.com", "ts.net", "evilts.net",
                 ".orange-pi.ts.net", "orange-pi..ts.net", "orange-pi.ts.net..",
                 "-orange-pi.ts.net", "orange-pi-.ts.net", "orange_pi.ts.net",
                 " orange-pi.ts.net", "orange-pi.ts.net\n", "orange-pi.ts.net\x00",
                 "orange-pi\\.ts.net", "оrange-pi.ts.net", "Kvm.ts.net",
                 "a" * 64 + ".ts.net", ".".join(["a" * 63] * 4) + ".ts.net")
        for dns in names:
            with self.subTest(dns=dns):
                data = {"BackendState": "Running", "Self": {"DNSName": dns}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertIsNone(status["dashboard_url"])
                data["TailscaleIPs"] = ["100.64.0.2"]
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertEqual(status["dashboard_url"], "https://100.64.0.2/")

    def test_device_name_is_normalized_display_text_only(self):
        for name, expected in (("  orange-pi  ", "orange-pi"), ("", None), ("   ", None),
                               (None, None), (True, None), (123, None), ([], None), ({}, None)):
            with self.subTest(name=name):
                data = {"BackendState": "Running", "Self": {"HostName": name},
                        "Peer": {"other": {"HostName": "not-this-appliance"}}}
                status = TailscaleClient(runner=FakeRunner([json.dumps(data)])).status()
                self.assertEqual(status["device_name"], expected)
                self.assertIsNone(status["dashboard_url"])

    def test_status_returns_only_public_fields_not_daemon_secrets(self):
        data = {"BackendState": "Running", "TailscaleIPs": ["100.64.0.2"],
                "AuthKey": "fixture-auth-secret", "PrivateKey": "fixture-private-secret",
                "Self": {"HostName": "orange-pi", "DNSName": "orange-pi.ts.net.",
                         "PrivateKey": "fixture-self-secret"},
                "Peer": {"other": {"Secret": "fixture-peer-secret"}}}
        runner = FakeRunner([json.dumps(data)])
        status = TailscaleClient(runner=runner).status()
        self.assertEqual(set(status), {"available", "connected", "state", "ips", "dns_name",
                                       "own_ips", "dashboard_url", "device_name", "tailnet_name", "login_state", "tls"})
        self.assertNotIn("secret", json.dumps(status))
        self.assertEqual(runner.calls[0][0], ["tailscale", "status", "--json"])
        runner = FakeRunner([subprocess.CalledProcessError(1, ["tailscale"],
                             output="fixture-output-secret", stderr="fixture-stderr-secret")])
        self.assertNotIn("secret", json.dumps(TailscaleClient(runner=runner).status()))

    def test_auth_key_is_not_in_result_or_error(self):
        runner = FakeRunner([""])
        result = TailscaleClient(runner=runner).up_with_key("tskey-auth-secret")
        self.assertNotIn("tskey-auth-secret", repr(result))
        self.assertNotIn("tskey-auth-secret", runner.calls[0][0])
        self.assertTrue(any(str(value).startswith("--auth-key=file:") for value in runner.calls[0][0]))
        failure = subprocess.CalledProcessError(1, ["tailscale"], stderr="failed")
        with self.assertRaises(TailscaleError) as ctx:
            TailscaleClient(runner=FakeRunner([failure])).up_with_key("tskey-auth-secret")
        self.assertNotIn("tskey-auth-secret", str(ctx.exception))

    def test_interactive_login_returns_only_url(self):
        output = json.dumps({'BackendState': 'NeedsLogin', 'AuthURL': 'https://login.tailscale.com/a/example'})
        result = TailscaleClient(runner=FakeRunner([output])).login_url()
        self.assertEqual(result, "https://login.tailscale.com/a/example")


if __name__ == "__main__":
    unittest.main()
