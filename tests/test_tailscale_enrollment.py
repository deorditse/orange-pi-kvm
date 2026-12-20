"""Disposable root enrollment adapter; no daemon, credentials or network changes."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

URL = 'https://login.tailscale.com/a/FIXTURE-NOT-A-REAL-TOKEN'


class EnrollmentTests(unittest.TestCase):
    def make(self):
        self.assertIsNotNone(importlib.util.find_spec('opikvm.tailscale_enrollment'),
                             'serialized root enrollment adapter missing')
        from opikvm.tailscale_enrollment import Enrollment
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        class Fixture(Enrollment):
            raw = {'BackendState': 'NeedsLogin', 'AuthURL': ''}
            publish = True
            def command(self, args, timeout=3):
                self.calls.append(args)
                if args[1:] == ['status', '--json']:
                    return json.dumps(self.raw)
                if args[1:] == ['up']:
                    if self.publish:
                        self.raw = {'BackendState': 'NeedsLogin', 'AuthURL': URL}
                    return ''
                raise AssertionError('unexpected command')
        item = Fixture(folder, folder / 'login.lock', expected_uid=os.getuid())
        item.calls = []
        return item

    def test_existing_pending_url_is_reused_and_running_is_never_reenrolled(self):
        item = self.make()
        item.raw = {'BackendState': 'NeedsLogin', 'AuthURL': URL}
        self.assertEqual(item.login(), URL)
        self.assertEqual(item.login(retry=True), URL)
        self.assertFalse(any(args[1:] == ['up'] for args in item.calls))
        item.raw = {'BackendState': 'Running', 'AuthURL': URL}
        for retry in [False, True]:
            with self.assertRaises(RuntimeError):
                item.login(retry=retry)
        self.assertFalse(any(args[1:] == ['up'] for args in item.calls))

    def test_failed_attempt_requires_explicit_retry_and_preserves_preferences(self):
        item = self.make()
        item.publish = False
        with self.assertRaises(RuntimeError):
            item.login()
        self.assertEqual(json.loads(item.metadata.read_text())['phase'], 'failed')
        with self.assertRaises(RuntimeError):
            item.login()
        self.assertEqual(sum(args[1:] == ['up'] for args in item.calls), 1)
        item.publish = True
        self.assertEqual(item.login(retry=True), URL)
        self.assertEqual(sum(args[1:] == ['up'] for args in item.calls), 2)
        self.assertEqual(json.loads(item.metadata.read_text()), {'phase': 'pending'})
        self.assertEqual(item.metadata.stat().st_mode & 0o777, 0o640)
        self.assertNotIn(URL, item.metadata.read_text())

    def test_status_reports_actual_attempt_without_url_or_poll_mutation(self):
        from opikvm.tailscale import TailscaleClient
        item = self.make()
        item.record('pending')
        raw = {'BackendState': 'NeedsLogin', 'AuthURL': ''}
        class Result:
            @property
            def stdout(self):
                return json.dumps(raw)
        client = TailscaleClient(lambda *args, **kwargs: Result())
        client.login_state_path = item.metadata
        before = item.metadata.read_bytes()
        self.assertEqual(client.status().get('login_state'), 'failed')
        self.assertEqual(item.metadata.read_bytes(), before)
        raw['AuthURL'] = URL
        self.assertEqual(client.status().get('login_state'), 'pending')
        raw['BackendState'] = 'Running'
        self.assertEqual(client.status().get('login_state'), 'running')
        self.assertNotIn(URL, json.dumps(client.status()))
        raw.update(BackendState='NeedsLogin', AuthURL='')
        item.metadata.unlink()
        self.assertEqual(client.status().get('login_state'), 'idle')

    def test_shell_login_uses_isolated_serialized_adapter(self):
        text = (Path(__file__).resolve().parents[1] / 'scripts/opikvm-helper.sh').read_text()
        self.assertIn('tailscale-login-retry)', text)
        for mode in ['login', 'retry', 'url']:
            self.assertIn('/usr/bin/python3 -I /opt/orange-pi-kvm/src/opikvm/tailscale_enrollment.py ' + mode, text)
        self.assertNotIn('rm -f /etc/opikvm/tailscale-login-url', text)

    def test_application_login_url_accessor_is_observational(self):
        from opikvm.tailscale import TailscaleClient
        calls = []
        def runner(args, **kwargs):
            calls.append(args)
            return type('Result', (), {'stdout': json.dumps({'BackendState': 'NeedsLogin', 'AuthURL': URL})})()
        self.assertEqual(TailscaleClient(runner).login_url(), URL)
        self.assertEqual(calls, [['tailscale', 'status', '--json']])

    def test_startup_window_is_bounded_and_malformed_metadata_is_inert(self):
        from opikvm.tailscale import TailscaleClient
        item = self.make()
        client = TailscaleClient(lambda *args, **kwargs: type('Result', (), {'stdout': '{"BackendState":"NeedsLogin"}'})())
        client.login_state_path = item.metadata
        item.record('starting')
        self.assertEqual(client.status()['login_state'], 'pending')
        os.utime(item.metadata, (0, 0))
        self.assertEqual(client.status()['login_state'], 'failed')
        item.metadata.write_text('{"phase":[]}')
        self.assertEqual(client.status()['login_state'], 'idle')
