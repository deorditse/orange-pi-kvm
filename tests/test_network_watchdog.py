import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from opikvm import network_service


class FakeManager:
    def __init__(self, mode='other', ready=True, profiles=None):
        self.mode = mode
        self.ready = ready
        self.profiles = profiles or []
        self.actions = []

    def status(self):
        return {'mode': self.mode, 'connection': 'resume-wifi', 'interface': 'wlan0'}

    def lan_ready(self, status):
        return self.ready

    def saved_clients(self):
        return self.profiles

    def activate_client(self, profile=None, timeout=15):
        self.actions.append(('client', profile, timeout))
        raise network_service.NetworkError('offline')

    def activate_setup(self, timeout=15):
        self.actions.append(('setup', timeout))
        self.mode = 'setup'


class WatchdogTests(unittest.TestCase):
    def watchdog(self, manager, clock):
        self.assertTrue(hasattr(network_service, 'NetworkWatchdog'), 'testable safe network watchdog missing')
        return network_service.NetworkWatchdog(manager, recovery_timeout=60, clock=lambda: clock[0])

    def test_preserves_manual_working_wifi_even_without_onboarding(self):
        clock = [0.0]
        manager = FakeManager()
        watchdog = self.watchdog(manager, clock)
        for now in [0, 30, 60, 120]:
            clock[0] = now
            watchdog.tick()
        self.assertEqual(manager.actions, [])

    def test_recovers_without_profiles_and_keeps_ap_stable(self):
        clock = [0.0]
        manager = FakeManager(mode='disconnected', ready=False)
        watchdog = self.watchdog(manager, clock)
        watchdog.tick()
        self.assertEqual(manager.actions, [('setup', 15)])
        clock[0] = 100
        watchdog.tick()
        self.assertEqual(len(manager.actions), 1)

    def test_failed_clients_fall_back_once_with_bounded_timeout(self):
        clock = [0.0]
        manager = FakeManager(mode='disconnected', ready=False, profiles=['uuid1', 'uuid2'])
        watchdog = self.watchdog(manager, clock)
        for _ in range(3):
            watchdog.tick()
            clock[0] += 15
        self.assertEqual([a[0] for a in manager.actions], ['client', 'client', 'setup'])
        self.assertTrue(all(a[-1] <= 15 for a in manager.actions))
        clock[0] = 180
        watchdog.tick()
        self.assertEqual(len(manager.actions), 3)

    def test_working_wifi_loss_starts_new_recovery(self):
        clock = [0.0]
        manager = FakeManager()
        watchdog = self.watchdog(manager, clock)
        watchdog.tick()
        manager.ready = False
        manager.mode = 'disconnected'
        clock[0] = 10
        watchdog.tick()
        self.assertEqual(manager.actions, [('setup', 15)])

    def test_in_progress_dhcp_gets_grace_then_bounded_ap_recovery(self):
        clock = [0.0]
        manager = FakeManager(mode='disconnected', ready=False, profiles=['uuid1'])
        manager.status = lambda: {'mode':'disconnected','state':'connecting (getting IP configuration)'}
        watchdog = self.watchdog(manager, clock)
        for now in [0, 20]:
            clock[0] = now
            watchdog.tick()
        self.assertEqual(manager.actions, [])
        clock[0] = 45
        watchdog.tick()
        self.assertEqual(manager.actions, [('setup', 15)])


if __name__ == '__main__':
    unittest.main()
