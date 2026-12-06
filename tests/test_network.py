import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.network import NetworkError, NetworkManager


class FakeRunner:
    def __init__(self, outputs=None):
        self.outputs = list(outputs or [])
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        result = self.outputs.pop(0) if self.outputs else ""
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(args, 0, stdout=result, stderr="")


class NetworkManagerTests(unittest.TestCase):
    def test_login_path_uses_observed_connected_interface_cidr_and_route(self):
        import json
        runner = FakeRunner(['wlan0:wifi:connected:resume-wifi\ntailscale0:tun:connected:tailscale',
                             'infrastructure', '192.168.0.162/24',
                             json.dumps([{'dev': 'wlan0', 'prefsrc': '192.168.0.162'}])])
        self.assertEqual(NetworkManager(runner=runner).login_path('192.168.0.20'), 'lan:wlan0')
        self.assertTrue(all(call[1]['timeout'] <= 5 for call in runner.calls))
        self.assertFalse(any('up' in call[0] or 'modify' in call[0] for call in runner.calls))
        runner = FakeRunner(['wlan0:wifi:connected:opikvm-setup', 'ap', '192.168.4.1/24',
                             json.dumps([{'dev': 'wlan0', 'prefsrc': '192.168.4.1'}])])
        self.assertEqual(NetworkManager(runner=runner).login_path('192.168.4.20'), 'ap:wlan0')

    def test_login_path_rejects_unobserved_private_tailnet_public_and_failed_observation(self):
        for peer, outputs in [('100.90.1.2', []), ('8.8.8.8', []),
                              ('192.168.0.20', ['wlan0:wifi:connected:resume-wifi', 'infrastructure', '10.0.0.2/24']),
                              ('192.168.0.20', ['wlan0:wifi:connected:resume-wifi', 'infrastructure', '192.168.0.2/24', '[{"dev":"tailscale0"}]']),
                              ('192.168.0.20', [subprocess.TimeoutExpired('nmcli', 5)])]:
            with self.subTest(peer=peer, outputs=outputs):
                self.assertIsNone(NetworkManager(runner=FakeRunner(outputs)).login_path(peer))

    def test_scan_parses_escaped_fields_and_hides_secrets(self):
        runner = FakeRunner(["Cafe\\:Guest:72:WPA2\nOpen:30:--\n"])
        networks = NetworkManager(runner=runner).scan()
        self.assertEqual(networks[0]["ssid"], "Cafe:Guest")
        self.assertEqual(networks[0]["signal"], 72)
        self.assertNotIn("password", networks[0])

    def test_setup_profile_is_idempotent(self):
        runner = FakeRunner(["wlan0:wifi\n", "opikvm-setup\n", ""])
        network = NetworkManager(runner=runner)
        network.ensure_setup_profile()
        commands = [call[0] for call in runner.calls]
        self.assertTrue(any("OrangePi-KVM-Setup" in command for command in commands))
        flat = " ".join(" ".join(command) for command in commands)
        self.assertIn("192.168.4.1/24", flat)
        self.assertIn("12345678", flat)
        self.assertIn("802-11-wireless-security.proto rsn", flat)
        self.assertIn("802-11-wireless-security.pairwise ccmp", flat)
        self.assertIn("802-11-wireless-security.group ccmp", flat)

    def test_connect_uses_argument_array_and_redacts_password(self):
        runner = FakeRunner([""])
        network = NetworkManager(runner=runner)
        network.connect("Office WiFi", "top-secret")
        args, kwargs = runner.calls[0]
        self.assertIsInstance(args, list)
        self.assertNotIn("top-secret", args)
        self.assertEqual(kwargs["input"], "top-secret\n")

    def test_errors_do_not_echo_password(self):
        failure = subprocess.CalledProcessError(10, ["nmcli"], stderr="bad")
        network = NetworkManager(runner=FakeRunner([failure]))
        with self.assertRaises(NetworkError) as ctx:
            network.connect("Office", "top-secret")
        self.assertNotIn("top-secret", str(ctx.exception))

    def test_unrelated_connected_profile_is_not_project_client(self):
        runner = FakeRunner(["wlan0:wifi:connected:home-profile\n"])
        self.assertEqual(NetworkManager(runner=runner).status()["mode"], "other")

    def test_transaction_created_wifi_is_reported_as_client(self):
        runner = FakeRunner(['wlan0:wifi:connected:opikvm-client-'+'a'*32])
        self.assertEqual(NetworkManager(runner=runner).status()['mode'], 'client')

    def test_manual_infrastructure_profile_with_lan_is_usable(self):
        runner = FakeRunner(['infrastructure', '192.168.0.162/24'])
        network = NetworkManager(runner=runner)
        self.assertTrue(hasattr(network, 'lan_ready'), 'LAN readiness missing')
        self.assertTrue(network.lan_ready({'mode': 'other', 'connection': 'resume-wifi', 'interface': 'wlan0'}))

    def test_link_local_or_another_ap_is_not_infrastructure_lan(self):
        network = NetworkManager(runner=FakeRunner(['ap']))
        self.assertTrue(hasattr(network, 'lan_ready'), 'LAN readiness missing')
        self.assertFalse(network.lan_ready({'mode': 'other', 'connection': 'another-ap', 'interface': 'wlan0'}))
        network = NetworkManager(runner=FakeRunner(['infrastructure', '169.254.1.2/16']))
        self.assertFalse(network.lan_ready({'mode': 'other', 'connection': 'home', 'interface': 'wlan0'}))

    def test_saved_clients_exclude_ap_and_use_uuid(self):
        runner = FakeRunner(['uuid1:802-11-wireless:resume-wifi\nuuid2:802-11-wireless:opikvm-setup\nuuid3:802-3-ethernet:wired', 'infrastructure'])
        network = NetworkManager(runner=runner)
        self.assertTrue(hasattr(network, 'saved_clients'), 'saved client enumeration missing')
        self.assertEqual(network.saved_clients(), ['uuid1'])

    def test_reset_forgets_generated_project_clients_but_not_manual_networks(self):
        runner = FakeRunner(['u1:opikvm-client\nu2:opikvm-client-' + 'a'*32 + '\nu3:resume-wifi\nu4:opikvm-client-not-ours', '', ''])
        network = NetworkManager(runner=runner)
        network.forget_project_client()
        deleted = [args for args, _ in runner.calls if 'delete' in args]
        self.assertEqual(deleted, [['nmcli','connection','delete','uuid','u1'], ['nmcli','connection','delete','uuid','u2']])

    def test_many_saved_access_points_cannot_delay_recovery_unboundedly(self):
        runner = FakeRunner(['\n'.join(f'u{i}:802-11-wireless:ap{i}' for i in range(40))] + ['ap']*40)
        self.assertEqual(NetworkManager(runner=runner).saved_clients(), [])
        self.assertLessEqual(len(runner.calls), 7)


if __name__ == "__main__":
    unittest.main()
