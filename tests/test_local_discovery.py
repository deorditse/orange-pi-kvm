"""Local discovery metadata uses the actual Avahi announcement, never a guess."""
import subprocess
import unittest
from opikvm.network import NetworkManager
from test_network import FakeRunner


class LocalDiscoveryTests(unittest.TestCase):
    def test_connected_status_exposes_observed_avahi_name(self):
        runner = FakeRunner(['wlan0:wifi:connected:home',
                             'Home\ninfrastructure\n', '192.168.10.8/24',
                             's "actual-board.local"\n'])
        observed = NetworkManager(runner=runner).status()
        self.assertEqual(observed.get('mdns_name'), 'actual-board.local')
        self.assertEqual(observed.get('management_url'), 'https://actual-board.local/')
        self.assertEqual(runner.calls[-1][0], ['busctl', '--system', '--timeout=1s', 'call',
                         'org.freedesktop.Avahi', '/', 'org.freedesktop.Avahi.Server',
                         'GetHostNameFqdn'])
        self.assertEqual(runner.calls[-1][1]['timeout'], 1)

    def test_invalid_announcements_never_create_a_management_link(self):
        values = ['s "foreign.example"', 's "https://board.local"',
                  's "user@board.local"', 's "board.local/"',
                  's "bad..local"', 's "-bad.local"', 's "a.local" extra',
                  'as 1 "board.local"', 's "board.local...',
                  's "board.local\\nnext"', 's "' + 'a' * 64 + '.local"']
        for value in values:
            with self.subTest(value=value):
                runner = FakeRunner(['wlan0:wifi:connected:home',
                                     'Home\ninfrastructure\n', '192.168.10.8/24', value])
                network = NetworkManager(runner=runner)
                observed = network.status()
                self.assertIn('mdns_name', observed)
                self.assertIsNone(observed['mdns_name'])
                self.assertIsNone(observed['management_url'])
                self.assertTrue(network.lan_ready(observed))

    def test_discovery_timeout_does_not_invalidate_working_lan(self):
        runner = FakeRunner(['wlan0:wifi:connected:home',
                             'Home\ninfrastructure\n', '192.168.10.8/24',
                             subprocess.TimeoutExpired('busctl', 1)])
        network = NetworkManager(runner=runner)
        observed = network.status()
        self.assertIn('mdns_name', observed)
        self.assertIsNone(observed['management_url'])
        self.assertTrue(network.lan_ready(observed))
        self.assertEqual(runner.calls[-1][1]['timeout'], 1)

    def test_disconnected_device_does_not_probe_discovery(self):
        runner = FakeRunner(['wlan0:wifi:disconnected:'])
        observed = NetworkManager(runner=runner).status()
        self.assertIn('mdns_name', observed)
        self.assertIsNone(observed['management_url'])
        self.assertEqual(len(runner.calls), 1)


if __name__ == '__main__':
    unittest.main()
