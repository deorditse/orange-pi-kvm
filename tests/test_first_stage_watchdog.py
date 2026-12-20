"""Deterministic budget evidence, not physical AP/DHCP acceptance."""
import unittest
from opikvm.network_service import NetworkWatchdog
from opikvm.network import NetworkError
from test_network_watchdog import FakeManager


class TimedManager(FakeManager):
    def __init__(self, clock, connecting=False, ready=False):
        super().__init__(mode='other' if ready else 'disconnected', ready=ready,
                         profiles=['saved-' + str(i) for i in range(100)])
        self.clock = clock
        self.connecting = connecting
        self.enumerations = 0

    def status(self):
        self.clock[0] += 8  # worst-case bounded status/metadata queries
        return {'mode': self.mode,
                'state': 'connecting (DHCP)' if self.connecting and self.mode != 'setup' else self.mode}

    def saved_clients(self):
        self.enumerations += 1
        self.clock[0] += 20
        return self.profiles[:]

    def activate_client(self, profile=None, timeout=15):
        self.clock[0] += timeout
        self.actions.append(('client', profile, timeout))
        raise NetworkError('fixture connection unavailable')

    def activate_setup(self, timeout=15):
        self.clock[0] += timeout
        super().activate_setup(timeout)

    def connectivity(self):
        raise AssertionError('Internet availability must not tear down usable LAN')


class FirstStageWatchdogTests(unittest.TestCase):
    def test_many_failed_profiles_leave_time_for_ap_and_do_not_flap(self):
        clock = [0.0]
        manager = TimedManager(clock)
        watchdog = NetworkWatchdog(manager, 60, clock=lambda: clock[0])
        for _ in range(10):
            watchdog.tick()
            if manager.mode == 'setup':
                break
            clock[0] += 2
        self.assertEqual(manager.mode, 'setup')
        self.assertLessEqual(clock[0], 90)
        self.assertEqual(manager.enumerations, 1)
        actions = manager.actions[:]
        for _ in range(4):
            clock[0] += 2
            watchdog.tick()
        self.assertEqual(manager.actions, actions)

    def test_dhcp_grace_and_ap_activation_fit_the_recovery_budget(self):
        clock = [0.0]
        manager = TimedManager(clock, connecting=True)
        watchdog = NetworkWatchdog(manager, 60, clock=lambda: clock[0])
        for _ in range(12):
            watchdog.tick()
            if manager.mode == 'setup':
                break
            clock[0] += 2
        self.assertEqual(manager.mode, 'setup')
        self.assertLessEqual(clock[0], 90)
        self.assertEqual(manager.enumerations, 0)
        self.assertEqual(manager.actions, [('setup', 15)])

    def test_working_lan_survives_without_internet_and_loss_starts_recovery(self):
        clock = [0.0]
        manager = TimedManager(clock, ready=True)
        watchdog = NetworkWatchdog(manager, 60, clock=lambda: clock[0])
        watchdog.tick()
        self.assertEqual(manager.actions, [])
        loss = clock[0]
        manager.ready = False
        manager.mode = 'disconnected'
        for _ in range(10):
            watchdog.tick()
            if manager.mode == 'setup':
                break
            clock[0] += 2
        self.assertEqual(manager.mode, 'setup')
        self.assertLessEqual(clock[0] - loss, 90)


if __name__ == '__main__':
    unittest.main()
