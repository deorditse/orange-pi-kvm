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
    def test_status_observes_ssid_and_addresses_without_scanning_or_profile_alias(self):
        runner = FakeRunner(['wlan0:wifi:connected:resume-wifi', 'Cafe:Guest\ninfrastructure',
                             '192.168.0.162/24\nfe80::1/64\nbad\n192.168.0.162/24'])
        status = NetworkManager(runner=runner).status()
        self.assertEqual(status.get('ssid'), 'Cafe:Guest')
        self.assertEqual(status.get('addresses'), ['192.168.0.162/24', 'fe80::1/64'])
        self.assertEqual(status['connection'], 'resume-wifi')
        self.assertEqual(status['mode'], 'other')
        self.assertEqual(status.get('wifi_mode'), 'infrastructure')
        self.assertEqual(len(runner.calls), 4)
        self.assertEqual(sum(args[0] == 'nmcli' for args, _ in runner.calls), 3)
        self.assertTrue(all(call[1]['timeout'] <= 1 for call in runner.calls[1:]))
        self.assertFalse(any('list' in args or 'up' in args for args, _ in runner.calls))

    def test_unusual_ssid_does_not_discard_observed_infrastructure_lan(self):
        for ssid in ('Office', 'Office\u2028Guest', 'Office\nGuest',
                     'Office\x00Guest', 'Office\rGuest', ''):
            with self.subTest(ssid=ssid):
                runner = FakeRunner(['wlan0:wifi:connected:resume-wifi',
                                     ssid + '\ninfrastructure\n', '192.168.0.162/24'])
                network = NetworkManager(runner=runner)
                status = network.status()
                self.assertEqual(status['wifi_mode'], 'infrastructure')
                self.assertEqual(status['ssid'], ssid or None)
                self.assertTrue(network.lan_ready(status))
                self.assertEqual(len(runner.calls), 4)
                self.assertTrue(all(call[1]['timeout'] <= 1 for call in runner.calls[1:]))
                self.assertFalse(any('list' in args or 'up' in args for args, _ in runner.calls))

    def test_status_missing_or_malformed_mode_cannot_establish_lan(self):
        for details in ('', 'Office', 'Office\n', 'Office\n\n',
                        'Office\nnot-infrastructure\n', 'Office\ninfrastructure\u2028\n',
                        'Office\nap\n'):
            with self.subTest(details=details):
                runner = FakeRunner(['wlan0:wifi:connected:resume-wifi', details,
                                     '192.168.0.162/24'])
                network = NetworkManager(runner=runner)
                self.assertFalse(network.lan_ready(network.status()))
                self.assertEqual(len(runner.calls), 4)

    def test_ssid_preserves_actual_spaces_and_backslashes(self):
        runner = FakeRunner(['wlan0:wifi:connected:resume-wifi', '  Cafe\\Guest  \ninfrastructure\n', '192.168.0.162/24'])
        self.assertEqual(NetworkManager(runner=runner).status()['ssid'], '  Cafe\\Guest  ')

    def test_status_metadata_for_setup_disconnected_unavailable_and_failed_queries(self):
        for outputs, expected in (
            (['wlan0:wifi:connected:opikvm-setup', 'OrangePi-KVM-Setup\nap', '192.168.4.1/24'],
             ('OrangePi-KVM-Setup', ['192.168.4.1/24'], 'setup')),
            (['wlan0:wifi:disconnected:'], (None, [], 'disconnected')),
            (['eth0:ethernet:connected:wired'], (None, [], 'unavailable')),
            (['wlan0:wifi:connected:resume-wifi', subprocess.TimeoutExpired('nmcli', 1),
              subprocess.TimeoutExpired('nmcli', 1)], (None, [], 'other'))):
            with self.subTest(outputs=outputs):
                status = NetworkManager(runner=FakeRunner(outputs)).status()
                self.assertEqual((status.get('ssid'), status.get('addresses'), status['mode']), expected)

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
        self.assertTrue(network.lan_ready({'mode': 'other', 'state': 'connected', 'connection': 'resume-wifi', 'interface': 'wlan0'}))

    def test_link_local_or_another_ap_is_not_infrastructure_lan(self):
        network = NetworkManager(runner=FakeRunner(['ap']))
        self.assertTrue(hasattr(network, 'lan_ready'), 'LAN readiness missing')
        self.assertFalse(network.lan_ready({'mode': 'other', 'state': 'connected', 'connection': 'another-ap', 'interface': 'wlan0'}))
        network = NetworkManager(runner=FakeRunner(['infrastructure', '169.254.1.2/16']))
        self.assertFalse(network.lan_ready({'mode': 'other', 'state': 'connected', 'connection': 'home', 'interface': 'wlan0'}))

    def test_lan_ready_requires_connected_infrastructure_and_usable_observed_address(self):
        for value, expected in [('192.168.0.162/24', True), ('8.8.8.8/24', True),
                                ('2001:4860::2/64', True), ('fd12::2/64', True),
                                ('169.254.1.2/16', False), ('fe80::1/64', False),
                                ('0.0.0.0/0', False), ('::/0', False),
                                ('127.0.0.1/8', False), ('::1/128', False),
                                ('224.0.0.1/4', False), ('ff02::1/64', False),
                                ('255.255.255.255/32', False), ('invalid', False)]:
            with self.subTest(value=value):
                runner = FakeRunner(['infrastructure', value])
                network = NetworkManager(runner=runner)
                status = {'mode': 'other', 'state': 'connected', 'connection': 'resume-wifi',
                          'interface': 'wlan0'}
                self.assertEqual(network.lan_ready(status), expected)
        runner = FakeRunner(['infrastructure', '192.168.0.162/24'])
        self.assertFalse(NetworkManager(runner=runner).lan_ready(
            {'mode': 'other', 'state': 'disconnected', 'connection': 'resume-wifi', 'interface': 'wlan0'}))
        self.assertEqual(runner.calls, [])

    def test_lan_ready_reuses_bounded_status_observation_without_more_queries(self):
        runner = FakeRunner(['wlan0:wifi:connected:resume-wifi', 'Home\ninfrastructure', '192.168.0.162/24'])
        network = NetworkManager(runner=runner)
        status = network.status()
        self.assertTrue(network.lan_ready(status))
        self.assertEqual(len(runner.calls), 4)
        self.assertEqual(sum(args[0] == 'nmcli' for args, _ in runner.calls), 3)
        for mode, addresses in [('ap', ['192.168.4.1/24']), (None, ['192.168.0.2/24']),
                                ('infrastructure', []), ('infrastructure', None)]:
            with self.subTest(mode=mode, addresses=addresses):
                self.assertFalse(network.lan_ready({**status, 'wifi_mode': mode, 'addresses': addresses}))
        self.assertEqual(len(runner.calls), 4)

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
