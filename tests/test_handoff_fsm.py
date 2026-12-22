"""Disposable durable handoff journals; all system commands are fake."""
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from opikvm import provisioning
from opikvm.state import ApplianceStateStore


class HandoffFSMTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = ApplianceStateStore(self.root / 'state.json')
        self.store.complete_onboarding('fixture-owner', 'fixture-panel-password', 'fixture-kvm')
        self.calls = []
        self.service = self.reopen()

    def run_command(self, args, **kwargs):
        self.calls.append((list(args), kwargs['timeout']))
        if args[0] == 'systemd-run':
            output = ''
        elif args[:5] == ['nmcli', '-g', 'GENERAL.CON-UUID', 'device', 'show']:
            output = 'fixture-previous-uuid'
        elif args[:5] == ['nmcli', '-g', 'IP4.ADDRESS', 'device', 'show']:
            output = '192.168.10.22/24'
        elif args[:5] == ['nmcli', '-t', '-f', 'DEVICE,TYPE', 'device']:
            output = 'eth-fixture:ethernet'
        elif args[:5] == ['nmcli', '--wait', '20', '--ask', 'device']:
            output = ''
        else:
            raise AssertionError('Unexpected fake command category')
        return subprocess.CompletedProcess(args, 0, stdout=output)

    def reopen(self, **kwargs):
        return provisioning.Provisioner(
            ApplianceStateStore(self.store.path), runner=kwargs.pop('runner', self.run_command),
            network_lock=self.root / 'network.lock', **kwargs)

    def submit(self):
        return self.service.submit({'ssid': 'fixture-network', 'wifi_password': 'fixture-wifi-password'})

    def request(self, transaction):
        return self.service.directory / (transaction + '.request')

    def durable_result(self, transaction):
        return json.loads((self.service.directory / (transaction + '.json')).read_text())

    def assert_failed_clean(self, transaction):
        record = self.reopen().status(transaction)
        self.assertEqual(record['state'], 'failed')
        self.assertEqual(self.durable_result(transaction), record)
        self.assertFalse(self.request(transaction).exists())
        # Do not expose secret-bearing content even if the assertion fails.
        self.assertFalse('fixture-wifi-password' in json.dumps(record))
        self.assertTrue(self.store.authenticate('fixture-owner', 'fixture-panel-password'))
        return record

    def test_missing_required_request_fields_become_durable_failure(self):
        result = self.submit()
        provisioning.atomic_json(self.request(result['id']), {})
        self.service.worker(result['id'])
        self.assert_failed_clean(result['id'])

    def test_schedule_exception_persists_failed_and_removes_request(self):
        observed = []

        def cannot_schedule(args, **kwargs):
            self.assertEqual(args[0], 'systemd-run')
            record = self.service.latest()
            self.assertEqual(record['state'], 'pending')
            self.assertTrue(self.request(record['id']).exists())
            observed.append(record['id'])
            raise subprocess.TimeoutExpired(['fixture-scheduler'], kwargs['timeout'])

        self.service.runner = cannot_schedule
        with self.assertRaises(provisioning.StateError):
            self.submit()
        self.assertEqual(len(observed), 1)
        self.assertEqual(self.assert_failed_clean(observed[0])['error'], 'Could not schedule network change')

    def test_real_contended_lock_reaches_ten_second_deadline_without_network(self):
        result = self.submit()
        self.calls.clear()
        clock = [0.0]
        sleeps = []

        def advance(seconds):
            sleeps.append(seconds)
            clock[0] += seconds

        errors = []

        def work():
            try:
                self.service.worker(result['id'])
            except BaseException as error:
                errors.append(error)

        with provisioning.exclusive(self.service.network_lock):
            with patch.object(provisioning.time, 'monotonic', side_effect=lambda: clock[0]), \
                    patch.object(provisioning.time, 'sleep', side_effect=advance):
                worker = threading.Thread(target=work)
                worker.start()
                worker.join(3)
                self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(clock[0], 10.0)
        self.assertTrue(sleeps)
        self.assertEqual(self.calls, [])
        self.assert_failed_clean(result['id'])

    def test_no_wifi_interface_fails_before_candidate_activation(self):
        result = self.submit()
        self.calls.clear()
        self.reopen(interface='').worker(result['id'])
        self.assertEqual(len(self.calls), 1)
        self.assertIn('DEVICE,TYPE', self.calls[0][0])
        self.assert_failed_clean(result['id'])

    def test_missing_request_becomes_durable_failure(self):
        result = self.submit()
        self.request(result['id']).unlink()
        self.calls.clear()
        self.service.worker(result['id'])
        self.assertEqual(self.calls, [])
        self.assert_failed_clean(result['id'])

    def test_malformed_request_json_becomes_durable_failure(self):
        result = self.submit()
        self.request(result['id']).write_text('{')
        self.calls.clear()
        self.service.worker(result['id'])
        self.assertEqual(self.calls, [])
        self.assert_failed_clean(result['id'])

    def test_wrong_request_field_types_fail_before_network_commands(self):
        invalid = [[], None, {'ssid': [], 'wifi_password': '', 'hidden': False},
                   {'ssid': 'fixture', 'wifi_password': [], 'hidden': False},
                   {'ssid': 'fixture', 'wifi_password': '', 'hidden': 'false'}]
        for payload in invalid:
            with self.subTest(payload_kind=type(payload).__name__):
                result = self.submit()
                provisioning.atomic_json(self.request(result['id']), payload)
                self.calls.clear()
                self.service.worker(result['id'])
                self.assertEqual(self.calls, [])
                self.assert_failed_clean(result['id'])

    def test_candidate_previous_and_setup_failures_retain_safe_durable_record(self):
        result = self.submit()
        self.calls.clear()

        def fail_activation(args, **kwargs):
            if 'connect' in args or 'up' in args:
                self.calls.append((list(args), kwargs['timeout']))
                raise subprocess.TimeoutExpired(['fixture-network'], kwargs['timeout'])
            return self.run_command(args, **kwargs)

        self.reopen(runner=fail_activation).worker(result['id'])
        record = self.assert_failed_clean(result['id'])
        activations = [args for args, _ in self.calls if 'connect' in args or 'up' in args]
        self.assertEqual(len(activations), 3)
        self.assertIn('connect', activations[0])
        self.assertEqual(activations[1][-2:], ['uuid', 'fixture-previous-uuid'])
        self.assertEqual(activations[2][-1], 'opikvm-setup')
        self.assertFalse(any('delete' in args for args, _ in self.calls))
        self.assertLessEqual(sum(timeout for _, timeout in self.calls) + 10, 90)
        self.assertEqual(record['error'], 'Network change interrupted or another network action is active')

    def test_real_interrupted_running_worker_reopens_at_strict_status_boundary(self):
        with patch.object(provisioning.time, 'time', return_value=1000.0):
            result = self.submit()
        child = '''
import os, subprocess, sys
from pathlib import Path
from opikvm.provisioning import Provisioner
from opikvm.state import ApplianceStateStore
def fake(args, **kwargs):
    if 'connect' in args:
        os._exit(23)
    output = '192.168.10.22/24' if 'IP4.ADDRESS' in args else 'fixture-previous-uuid'
    return subprocess.CompletedProcess(args, 0, stdout=output)
root = Path(sys.argv[1])
Provisioner(ApplianceStateStore(root / 'state.json'), runner=fake,
            network_lock=root / 'network.lock').worker(sys.argv[2])
'''
        # The child has no real command runner; abrupt exit leaves actual running bytes.
        # Set only its status clock so the deliberately old fixture is not expired on entry.
        child = "import opikvm.provisioning as p; p.time.time = lambda: 1000.0\n" + child
        completed = subprocess.run([sys.executable, '-c', child, str(self.root), result['id']],
                                   check=False, capture_output=True, timeout=5)
        self.assertEqual(completed.returncode, 23)
        self.assertEqual(self.durable_result(result['id'])['state'], 'running')
        self.assertTrue(self.request(result['id']).exists())
        for now in (1119.999, 1120.0):
            with self.subTest(now=now), patch.object(provisioning.time, 'time', return_value=now):
                self.assertEqual(self.reopen().status(result['id'])['state'], 'running')
                self.assertTrue(self.request(result['id']).exists())
        with patch.object(provisioning.time, 'time', return_value=1120.001):
            failed = self.assert_failed_clean(result['id'])
        with patch.object(provisioning.time, 'time', return_value=5000.0):
            self.assertEqual(self.reopen().status(result['id']), failed)

    def test_terminal_success_is_not_expired_by_status_polling(self):
        result = self.submit()
        self.service.worker(result['id'])
        terminal = self.durable_result(result['id'])
        self.assertEqual(terminal['state'], 'succeeded')
        with patch.object(provisioning.time, 'time', return_value=result['created_at'] + 1000):
            self.assertEqual(self.reopen().status(result['id']), terminal)
        self.assertEqual(self.durable_result(result['id']), terminal)

    def test_failed_result_writes_propagate_without_inventing_durable_failure(self):
        result = self.submit()
        real_atomic_json = provisioning.atomic_json
        rejected = []

        def fail_result_writes(path, data, *args, **kwargs):
            if path.suffix == '.json' and data.get('state') == 'failed':
                rejected.append(data['state'])
                raise OSError('fixture storage unavailable')
            return real_atomic_json(path, data, *args, **kwargs)

        def fail_candidate(args, **kwargs):
            if 'connect' in args:
                raise subprocess.TimeoutExpired(['fixture-network'], kwargs['timeout'])
            if 'up' in args:
                return subprocess.CompletedProcess(args, 0, stdout='')
            return self.run_command(args, **kwargs)

        with patch.object(provisioning, 'atomic_json', side_effect=fail_result_writes):
            with self.assertRaisesRegex(OSError, 'fixture storage unavailable'):
                self.reopen(runner=fail_candidate).worker(result['id'])
        self.assertEqual(rejected, ['failed', 'failed'])
        self.assertEqual(self.durable_result(result['id'])['state'], 'running')
        self.assertFalse(self.request(result['id']).exists())
        # Existing recovery contract: uncertainty remains until status expires it;
        # a failed write is not evidence that a terminal failure was persisted.
        with patch.object(provisioning.time, 'time', return_value=result['created_at'] + 120.001):
            self.assert_failed_clean(result['id'])


if __name__ == '__main__':
    unittest.main()
