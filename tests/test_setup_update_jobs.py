"""Native disposable update jobs; never invoke host network/systemd actions."""
import json
import fcntl
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from test_updater import make_appliance, engine, commit


class SetupUpdateJobsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.a = make_appliance(Path(self.temp.name))
        self.u = engine(self.a)
        self.u.setup_epoch = lambda: 'boot:network-1'
        self.u.setup_service_active = lambda: False
        self.calls = []
        self.u.enqueue_setup = lambda: self.calls.append('start')

    def test_idle_read_and_check_persist_before_fixed_enqueue(self):
        self.assertTrue(hasattr(self.u, 'setup_status'), 'root setup lifecycle missing')
        idle = self.u.setup_status()
        self.assertEqual(idle['phase'], 'idle')
        self.assertFalse(idle['resolved'])
        self.assertEqual(self.calls, [])
        def enqueue():
            record = json.loads((self.u.config.state_dir / 'status.json').read_text())
            self.assertEqual(record['phase'], 'queued')
            self.calls.append(record['job_id'])
        self.u.enqueue_setup = enqueue
        queued = self.u.setup_check()
        self.assertRegex(queued['job_id'], '^[0-9a-f]{32}$')
        self.assertEqual(queued['phase'], 'queued')
        self.assertEqual(self.u.setup_check()['job_id'], queued['job_id'])
        self.assertEqual(self.calls, [queued['job_id']])
        self.assertEqual(set(queued), {'job_id', 'phase', 'installed_sha', 'available_sha', 'resolved', 'can_continue', 'acknowledged', 'error'})

    def test_real_unchanged_run_preserves_job_and_rejects_stale_epoch(self):
        job = self.u.setup_check()['job_id']
        self.assertEqual(self.u.run(), 'unchanged')
        result = self.u.setup_status()
        self.assertEqual(result['phase'], 'unchanged')
        self.assertEqual(result['job_id'], job)
        self.assertTrue(result['resolved'])
        self.assertEqual(self.u.restarts, [])
        self.u.setup_epoch = lambda: 'boot:network-2'
        self.assertFalse(self.u.setup_status()['resolved'])

    def test_real_updated_run_keeps_job_through_restart(self):
        candidate = commit(self.a)
        job = self.u.setup_check()['job_id']
        restart = self.u.restart
        def observe(units):
            observer = engine(self.a)
            observer.setup_epoch = self.u.setup_epoch
            progress = observer.setup_status()
            self.assertEqual(progress['job_id'], job)
            self.assertEqual(progress['phase'], 'activating')
            self.assertFalse(progress['resolved'])
            restart(units)
        self.u.restart = observe
        self.assertEqual(self.u.run(), 'updated')
        result = self.u.setup_status()
        self.assertEqual(result['phase'], 'updated')
        self.assertEqual(result['installed_sha'], candidate)
        self.assertTrue(result['resolved'])

    def test_enqueue_releases_worker_lock_before_starting_service(self):
        def enqueue():
            with (self.u.config.state_dir / 'update.lock').open('a') as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.calls.append('started-with-lock-free')
        self.u.enqueue_setup = enqueue
        result = self.u.setup_check()
        self.assertEqual(result['phase'], 'queued')
        self.assertEqual(self.calls, ['started-with-lock-free'])

    def test_only_current_completed_failure_can_be_acknowledged(self):
        job = self.u.setup_check()['job_id']
        self.u.report('offline')
        self.assertTrue(self.u.setup_status()['can_continue'])
        with self.assertRaises(RuntimeError):
            self.u.setup_continue('f' * 32)
        result = self.u.setup_continue(job)
        self.assertTrue(result['acknowledged'])
        self.assertTrue(result['resolved'])
        self.u.setup_epoch = lambda: 'different-network'
        self.assertFalse(self.u.setup_status()['resolved'])

    def test_active_job_and_installer_journal_prevent_continuation(self):
        job = self.u.setup_check()['job_id']
        with self.assertRaises(RuntimeError):
            self.u.setup_continue(job)
        self.u.report('offline')
        pending = self.u.config.state_dir / 'installer-transaction.json'
        pending.write_text('{}')
        self.assertFalse(self.u.setup_status()['can_continue'])
        with self.assertRaises(RuntimeError):
            self.u.setup_continue(job)

    def test_dead_queued_job_is_projected_as_failure_without_poll_writes(self):
        job = self.u.setup_check()['job_id']
        status = self.u.config.state_dir / 'status.json'
        data = json.loads(status.read_text())
        data['updated_at'] = 0
        self.u.atomic_json(status, data)
        before = status.read_bytes()
        result = self.u.setup_status()
        self.assertEqual(result['phase'], 'failed')
        self.assertTrue(result['can_continue'])
        self.assertEqual(status.read_bytes(), before)
        self.assertTrue(self.u.setup_continue(job)['resolved'])

    def test_setup_cli_modes_return_public_json_and_require_root(self):
        from opikvm import updater
        def invoke(arguments, uid=0):
            output = io.StringIO()
            with patch.object(updater.os, 'geteuid', return_value=uid), \
                    patch.object(updater, 'load_config', return_value=self.u.config), \
                    patch.object(updater, 'Updater', return_value=self.u), \
                    patch('grp.getgrnam', return_value=SimpleNamespace(gr_gid=123)), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                try:
                    result = updater.main(arguments)
                except SystemExit as exc:
                    result = exc.code
            return result, output.getvalue()
        result, output = invoke(['--setup-status'])
        self.assertEqual(result, 0, 'setup CLI flags missing')
        self.assertEqual(json.loads(output)['phase'], 'idle')
        result, output = invoke(['--setup-check'])
        self.assertEqual(result, 0)
        job = json.loads(output)['job_id']
        self.u.report('offline')
        result, output = invoke(['--setup-continue', job])
        self.assertEqual(result, 0)
        self.assertTrue(json.loads(output)['resolved'])
        self.assertEqual(invoke(['--setup-status'], uid=1000), (1, ''))

    def test_accepted_enqueue_timeout_stays_correlated_until_real_worker_finishes(self):
        active = [False]
        self.u.setup_service_active = lambda: active[0]
        def accepted_but_reply_lost():
            active[0] = True
            raise TimeoutError('fixture: accepted start, reply timed out')
        self.u.enqueue_setup = accepted_but_reply_lost
        result = self.u.setup_check()
        job = result['job_id']
        self.assertEqual(result['phase'], 'queued')
        self.assertFalse(result['can_continue'])
        before = (self.u.config.state_dir / 'status.json').read_bytes()
        with self.assertRaises(RuntimeError):
            self.u.setup_continue(job)
        self.assertEqual((self.u.config.state_dir / 'status.json').read_bytes(), before)
        self.assertEqual(self.u.run(), 'unchanged')
        self.assertEqual(self.u.setup_status()['job_id'], job)
        self.assertFalse(self.u.setup_status()['resolved'])
        active[0] = False
        self.assertTrue(self.u.setup_status()['resolved'])

    def test_terminal_failure_requires_confirmed_inactive_service_for_continue_or_check(self):
        job = self.u.setup_check()['job_id']
        self.u.report('offline')
        before = (self.u.config.state_dir / 'status.json').read_bytes()
        for observed in [True, None]:
            with self.subTest(service=observed):
                self.u.setup_service_active = lambda: observed
                self.assertFalse(self.u.setup_status()['can_continue'])
                with self.assertRaises(RuntimeError):
                    self.u.setup_continue(job)
                with self.assertRaises(RuntimeError):
                    self.u.setup_check()
                self.assertEqual((self.u.config.state_dir / 'status.json').read_bytes(), before)
        self.u.setup_service_active = lambda: False
        self.assertTrue(self.u.setup_continue(job)['resolved'])

    def test_service_probe_requires_both_activity_and_pending_job_observations(self):
        from opikvm.updater import Updater
        for output, expected in [
            ('ActiveState=inactive\n', None),
            ('ActiveState=inactive\nJob=\n', False),
            ('ActiveState=failed\nJob=0\n', False),
            ('ActiveState=inactive\nJob=321\n', True),
            ('ActiveState=activating\nJob=\n', True),
            ('', None),
        ]:
            with self.subTest(output=output), patch.object(self.u, 'command', return_value=output):
                self.assertIs(Updater.setup_service_active(self.u), expected)
