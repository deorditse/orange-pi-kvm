import json
import sys
import tempfile
import unittest
import subprocess
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from opikvm import provisioning
from opikvm.state import StateError
from opikvm.state import ApplianceStateStore


class BootstrapTests(unittest.TestCase):
    def test_token_is_hashed_single_use_expiring_and_replaceable(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = provisioning.BootstrapStore(Path(tmp) / 'bootstrap.json', clock=lambda: 1000)
            token = store.issue()
            self.assertNotIn(token, store.path.read_text())
            store.consume(token)
            with self.assertRaises(StateError):
                store.consume(token)
            token = store.issue()
            replacement = store.issue()
            with self.assertRaises(StateError):
                store.consume(token)
            store.clock = lambda: 1601
            with self.assertRaises(StateError):
                store.consume(replacement)

    def test_attempt_limit_is_durable_and_success_does_not_bypass_lockout(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bootstrap.json'
            store = provisioning.BootstrapStore(path, clock=lambda: 1000)
            token = store.issue()
            for _ in range(5):
                with self.assertRaises(StateError):
                    provisioning.BootstrapStore(path, clock=lambda: 1000).consume('invalid')
            with self.assertRaisesRegex(StateError, 'Too many'):
                store.consume(token)
            store.clock = lambda: 1061
            store.consume(token)


class TransactionTests(unittest.TestCase):
    def test_explicit_handoff_waits_for_brief_watchdog_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp)/'network.lock'
            def runner(args, **kw):
                return subprocess.CompletedProcess(args, 0, stdout='192.168.0.22/24' if 'IP4.ADDRESS' in args else 'previous-uuid')
            service = provisioning.Provisioner(ApplianceStateStore(Path(tmp)/'state.json'), runner=runner, network_lock=lock)
            result = service.submit({'ssid':'Office'})
            with provisioning.exclusive(lock):
                worker = threading.Thread(target=service.worker, args=(result['id'],))
                worker.start()
                time.sleep(.05)
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(service.status(result['id'])['state'], 'succeeded')

    def test_overlap_is_rejected_and_crashed_transaction_becomes_durable_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            service = provisioning.Provisioner(store, runner=lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=''))
            first = service.submit({'username': 'admin', 'password': 'long-password', 'hostname': 'kvm-one', 'ssid': 'Office'})
            with self.assertRaisesRegex(StateError, 'already active'):
                service.submit({'ssid': 'Other'})
            path = service.directory / (first['id'] + '.json')
            data = json.loads(path.read_text())
            data['created_at'] = 1
            provisioning.atomic_json(path, data)
            self.assertEqual(service.status(first['id'])['state'], 'failed')
            self.assertFalse((service.directory / (first['id'] + '.request')).exists())
            self.assertEqual(service.latest()['id'], first['id'])

    def test_worker_discovers_interface_and_does_not_race_watchdog(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            lock = Path(tmp) / 'network.lock'
            calls = []
            def runner(args, **kw):
                calls.append(args)
                if 'connect' in args:
                    with self.assertRaises(BlockingIOError):
                        with provisioning.exclusive(lock, blocking=False):
                            pass
                output = 'wlan9:wifi' if 'DEVICE,TYPE' in args else ('192.168.0.22/24' if 'IP4.ADDRESS' in args else 'previous-uuid')
                return subprocess.CompletedProcess(args, 0, stdout=output)
            service = provisioning.Provisioner(store, runner=runner, network_lock=lock, interface='')
            result = service.submit({'ssid': 'Office'})
            service.worker(result['id'])
            self.assertEqual(service.status(result['id'])['state'], 'succeeded')
            self.assertIn('wlan9', next(args for args in calls if 'connect' in args))
            schedule = next(args for args in calls if args[0] == 'systemd-run')
            self.assertTrue(any(arg.startswith('--setenv=PYTHONPATH=') for arg in schedule))

    def test_failure_falls_back_to_setup_inside_ninety_second_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            def runner(args, **kw):
                calls.append((args, kw['timeout']))
                if 'connect' in args or 'uuid' in args:
                    raise subprocess.TimeoutExpired(args, kw['timeout'])
                return subprocess.CompletedProcess(args, 0, stdout='wlan0:wifi' if 'DEVICE,TYPE' in args else 'previous-uuid')
            service = provisioning.Provisioner(ApplianceStateStore(Path(tmp) / 'state.json'), runner=runner,
                                               network_lock=Path(tmp) / 'network.lock', interface='')
            result = service.submit({'ssid': 'Office'})
            service.worker(result['id'])
            network_calls = [(args, timeout) for args, timeout in calls if args[0] == 'nmcli']
            self.assertLessEqual(sum(timeout for args, timeout in network_calls), 90)
            self.assertEqual(network_calls[-1][0][-1], 'opikvm-setup')
            self.assertEqual(service.status(result['id'])['state'], 'failed')

    def test_failed_handoff_reports_the_restored_lan_address(self):
        with tempfile.TemporaryDirectory() as tmp:
            def runner(args, **kw):
                if 'connect' in args:
                    raise subprocess.TimeoutExpired(args, kw['timeout'])
                return subprocess.CompletedProcess(args, 0, stdout='192.168.0.162/24' if 'IP4.ADDRESS' in args else 'previous-uuid')
            service = provisioning.Provisioner(ApplianceStateStore(Path(tmp) / 'state.json'), runner=runner,
                                               network_lock=Path(tmp) / 'network.lock')
            result = service.submit({'ssid': 'Office'})
            service.worker(result['id'])
            self.assertEqual(service.status(result['id'])['addresses'], ['https://192.168.0.162/'])

    def test_bootstrap_completes_only_once_and_existing_settings_need_reauthentication(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            service = provisioning.Provisioner(store, runner=lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=''))
            token = provisioning.BootstrapStore(Path(tmp) / 'bootstrap.json').issue()
            payload = {'bootstrap_token': 'invalid', 'username': 'admin', 'password': 'long-password', 'hostname': 'kvm-one'}
            with self.assertRaises(StateError):
                service.submit(payload)
            self.assertFalse(store.load().onboarding_complete)
            payload['bootstrap_token'] = token
            service.submit(payload)
            with self.assertRaises(StateError):
                service.submit(payload)
            with self.assertRaises(StateError):
                service.submit({'hostname': 'changed'})
            service.submit({'hostname': 'changed', 'current_username': 'admin', 'current_password': 'long-password'})
            self.assertEqual(store.load().hostname, 'changed')

    def test_failed_network_restores_previous_profile_without_deleting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            def runner(args, **kw):
                calls.append(args)
                if 'connect' in args:
                    raise subprocess.TimeoutExpired(args, 55)
                return subprocess.CompletedProcess(args, 0, stdout='previous-uuid')
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            service = provisioning.Provisioner(store, runner=runner, network_lock=Path(tmp) / 'network.lock')
            result = service.submit({'username': 'admin', 'password': 'long-password', 'hostname': 'kvm-one', 'ssid': 'Office'})
            service.worker(result['id'])
            self.assertEqual(service.status(result['id'])['state'], 'failed')
            self.assertIn(['nmcli', '--wait', '15', 'connection', 'up', 'uuid', 'previous-uuid'], calls)
            self.assertFalse(any('delete' in args for args in calls))
            self.assertTrue(store.authenticate('admin', 'long-password'))

    def test_credentials_survive_disconnection_and_worker_persists_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            def runner(args, **kwargs):
                calls.append((args, kwargs))
                output = '192.168.0.22/24' if 'IP4.ADDRESS' in args else 'previous-uuid'
                return subprocess.CompletedProcess(args, 0, stdout=output)
            service = provisioning.Provisioner(store, runner=runner, network_lock=Path(tmp) / 'network.lock')
            result = service.submit({'username': 'admin', 'password': 'long-password',
                                     'hostname': 'kvm-one', 'ssid': 'Office', 'wifi_password': 'wifi-secret'})
            self.assertTrue(store.authenticate('admin', 'long-password'))
            self.assertEqual(service.status(result['id'])['state'], 'pending')
            self.assertNotIn('wifi-secret', json.dumps(service.status(result['id'])))
            service.worker(result['id'])
            self.assertEqual(service.status(result['id'])['state'], 'succeeded')
            self.assertEqual(service.status(result['id'])['addresses'], ['https://192.168.0.22/'])
            self.assertFalse((service.directory / (result['id'] + '.request')).exists())
            self.assertTrue(any('systemd-run' == args[0] for args, _ in calls))
            self.assertNotIn('wifi-secret', str([args for args, _ in calls]))

if __name__ == '__main__':
    unittest.main()
