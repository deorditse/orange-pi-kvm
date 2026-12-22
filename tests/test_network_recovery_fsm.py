"""Watchdog transitions with real LAN/queue/activation logic, no nmcli."""
import unittest

from opikvm.network import NetworkError, NetworkManager
from opikvm.network_service import NetworkWatchdog


class RecoveryManager(NetworkManager):
    """Only observation and command transport are simulated."""
    def __init__(self, clock):
        super().__init__(interface='fixture-wlan')
        self.clock = clock
        self.ready = False
        self.setup = False
        self.client_succeeds = True
        self.client_becomes_ready = True
        self.status_failures = 0
        self.enumeration_failures = 0
        self.ap_failures = 0
        self.enumerations = 0
        self.actions = []
        self.observations = []

    def status(self):
        self.clock[0] += 1
        if self.status_failures:
            self.status_failures -= 1
            raise NetworkError('fixture observation failure')
        value = {'mode': 'setup' if self.setup else ('client' if self.ready else 'disconnected'),
                 'state': 'connected' if self.ready else 'disconnected',
                 'wifi_mode': 'infrastructure',
                 'addresses': ['192.0.2.10/24'] if self.ready else []}
        self.observations.append(dict(value))
        return value

    def _run(self, args, *, timeout=5, **kwargs):
        if args == ['nmcli', '-t', '--escape', 'yes', '-f', 'UUID,TYPE,NAME', 'connection', 'show']:
            self.enumerations += 1
            self.clock[0] += 2
            if self.enumeration_failures:
                self.enumeration_failures -= 1
                raise NetworkError('fixture enumeration failure')
            return 'saved-one:802-11-wireless:one\nsaved-two:802-11-wireless:two'
        if args[:3] == ['nmcli', '-g', '802-11-wireless.mode']:
            return 'infrastructure'
        if args[:2] == ['nmcli', '--wait'] and args[3:5] == ['connection', 'up']:
            self.clock[0] += timeout
            self.actions.append((args[-2], args[-1], timeout))
            if args[-2:] == ['id', self.setup_profile]:
                if self.ap_failures:
                    self.ap_failures -= 1
                    raise NetworkError('fixture AP failure')
                self.setup = True
                return ''
            if not self.client_succeeds:
                raise NetworkError('fixture client failure')
            self.ready = self.client_becomes_ready
            return ''
        raise AssertionError('Unexpected command: %r' % args)


class NetworkRecoveryFSMTests(unittest.TestCase):
    def setUp(self):
        self.clock = [0.0]
        self.manager = RecoveryManager(self.clock)
        self.watchdog = NetworkWatchdog(self.manager, 60, clock=lambda: self.clock[0])

    def assert_hold(self):
        actions = self.manager.actions[:]
        enumerations = self.manager.enumerations
        for _ in range(4):
            self.clock[0] += 30
            self.watchdog.tick()
        self.assertEqual(self.manager.actions, actions)
        self.assertEqual(self.manager.enumerations, enumerations)
        self.assertIsNone(self.watchdog.pending)
        self.assertIsNone(self.watchdog.disconnected_since)

    def test_saved_client_success_fresh_lan_clears_queue_then_loss_reenumerates(self):
        self.watchdog.tick()
        self.assertEqual(self.manager.actions, [('uuid', 'saved-one', 15)])
        self.assertEqual([x['mode'] for x in self.manager.observations], ['disconnected', 'client'])
        self.assert_hold()
        self.manager.ready = False
        self.watchdog.tick()
        self.assertEqual(self.manager.enumerations, 2)
        self.assertEqual(self.manager.actions[-1], ('uuid', 'saved-one', 15))
        self.assert_hold()

    def test_command_success_without_observed_lan_keeps_next_profile_pending(self):
        self.manager.client_becomes_ready = False
        self.watchdog.tick()
        self.assertEqual(self.watchdog.pending, ['saved-two'])
        self.assertEqual(self.watchdog.disconnected_since, 0)
        self.manager.client_becomes_ready = True
        self.watchdog.tick()
        self.assertEqual([a[1] for a in self.manager.actions], ['saved-one', 'saved-two'])
        self.assert_hold()

    def test_status_failure_then_fresh_lan_never_disrupts_working_connection(self):
        self.manager.status_failures = 1
        self.watchdog.tick()
        self.assertEqual(self.watchdog.disconnected_since, 0)
        self.assertEqual(self.manager.actions, [])
        self.manager.ready = True
        self.clock[0] = 60
        self.watchdog.tick()
        self.assert_hold()
        self.assertEqual(self.manager.actions, [])

    def test_enumeration_failure_then_fresh_lan_resets_without_activation(self):
        self.manager.enumeration_failures = 1
        self.watchdog.tick()
        self.assertEqual(self.manager.enumerations, 1)
        self.assertEqual(self.watchdog.disconnected_since, 0)
        self.manager.ready = True
        self.clock[0] = 60
        self.watchdog.tick()
        self.assert_hold()
        self.assertEqual(self.manager.actions, [])

    def test_persistent_status_failure_retries_ap_then_holds_fresh_lan(self):
        self.manager.status_failures = 3
        self.manager.ap_failures = 1
        self.watchdog.tick()
        self.clock[0] = 44
        self.watchdog.tick()
        self.assertEqual(self.manager.actions, [('id', 'opikvm-setup', 15)])
        self.watchdog.tick()
        self.assertTrue(self.manager.setup)
        self.assertLessEqual(self.clock[0], 90)
        self.assertEqual(self.manager.actions, [('id', 'opikvm-setup', 15)] * 2)
        self.manager.setup = False
        self.manager.ready = True
        self.watchdog.tick()
        self.assert_hold()

    def test_persistent_enumeration_failure_falls_back_within_budget(self):
        self.manager.enumeration_failures = 100
        for now in [0, 20, 42]:
            self.clock[0] = now
            self.watchdog.tick()
        self.assertTrue(self.manager.setup)
        self.assertLessEqual(self.clock[0], 90)
        self.assertEqual(self.manager.actions, [('id', 'opikvm-setup', 15)])
        self.assert_hold()

    def test_ap_failure_next_tick_fresh_lan_prevents_another_activation(self):
        self.manager.client_succeeds = False
        self.watchdog.tick()
        self.clock[0] = 42
        # The existing exception branch can make one immediate bounded retry.
        self.manager.ap_failures = 2
        self.watchdog.tick()
        self.assertFalse(self.manager.setup)
        self.assertLessEqual(self.clock[0], 90)
        self.manager.ready = True
        self.watchdog.tick()
        self.assertEqual([a[0] for a in self.manager.actions], ['uuid', 'id', 'id'])
        self.assert_hold()

    def test_repeated_ap_failure_is_bounded_per_tick_and_recovers_to_stable_ap(self):
        self.manager.client_succeeds = False
        self.manager.ap_failures = 2
        self.watchdog.tick()
        self.clock[0] = 42
        self.watchdog.tick()
        self.assertEqual(len(self.manager.actions), 3)
        self.assertFalse(self.manager.setup)
        self.watchdog.tick()
        self.assertTrue(self.manager.setup)
        self.assertLessEqual(self.clock[0], 90)
        self.assertTrue(all(0 < action[-1] <= 15 for action in self.manager.actions))
        self.assert_hold()
