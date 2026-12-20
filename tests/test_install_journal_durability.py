"""Disposable failures around durable installer completion; no live platform IO."""
import json
from pathlib import Path
from unittest.mock import patch
import unittest

import test_install_runtime as fixtures


class JournalDurabilityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.InstallerRuntimeTests('runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.helper = fixtures.load_helper()
        self.calls = []

        def run(args):
            self.calls.append(args)
            return 'disabled' if 'is-enabled' in args else ''
        self.installer = self.helper.PlatformInstall(self.root, run=run)
        self.transaction = {'old': {}, 'platform': {}, 'active': {}, 'started': []}

    def record(self):
        return json.loads(self.installer.journal.read_text())

    def test_terminal_marker_is_durable_before_the_journal_is_deleted(self):
        self.installer.persist(self.transaction)
        unlink = Path.unlink
        observed = []

        def checked(path, *args, **kwargs):
            if path == self.installer.journal:
                observed.append(self.record().get('finalized'))
                self.assertIs(observed[-1], True)
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', checked):
            self.installer.retire_journal(self.transaction)
        self.assertEqual(observed, [True])
        self.assertNotIn('finalized', self.transaction)
        self.assertFalse(self.installer.journal.exists())

    def test_terminal_write_failure_before_replace_never_starts_rollback(self):
        release = self.fixture.platform_release()
        atomic = self.helper.atomic_file

        def fail_terminal(path, data, mode=0o644):
            if path == self.installer.journal and json.loads(data).get('finalized') is True:
                raise OSError('fixture terminal file fsync failure')
            return atomic(path, data, mode)
        with patch.object(self.helper, 'atomic_file', side_effect=fail_terminal), \
                patch.object(self.installer, 'rollback') as rollback:
            with self.assertRaisesRegex(RuntimeError, 'finalization uncertain'):
                self.installer.activate(release)
            rollback.assert_not_called()
        self.assertEqual(self.installer.live.resolve(), release)
        self.assertIsNot(self.record().get('finalized'), True)
        self.assertEqual(self.installer.journal.stat().st_mode & 0o777, 0o600)

    def test_terminal_directory_fsync_failure_keeps_candidate_and_cleanup_only_recovery(self):
        release = self.fixture.platform_release()
        sync = self.helper.sync_dir

        def fail_terminal(path):
            if path == self.installer.state and self.installer.journal.exists() and self.record().get('finalized') is True:
                raise OSError('fixture terminal directory fsync failure')
            return sync(path)
        with patch.object(self.helper, 'sync_dir', side_effect=fail_terminal), \
                patch.object(self.installer, 'rollback') as rollback:
            with self.assertRaisesRegex(RuntimeError, 'finalization uncertain'):
                self.installer.activate(release)
            rollback.assert_not_called()
        self.assertEqual(self.installer.live.resolve(), release)
        self.assertIs(self.record()['finalized'], True)
        self.calls.clear()
        self.installer.recover()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.installer.journal.exists())

    def test_unlink_failure_after_terminal_publication_is_cleanup_only(self):
        release = self.fixture.platform_release()
        unlink = Path.unlink

        def fail_cleanup(path, *args, **kwargs):
            if path == self.installer.journal and self.record().get('finalized') is True:
                raise OSError('fixture terminal unlink failure')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail_cleanup), \
                patch.object(self.installer, 'rollback') as rollback:
            with self.assertRaisesRegex(RuntimeError, 'finalization uncertain'):
                self.installer.activate(release)
            rollback.assert_not_called()
        self.assertIs(self.record()['finalized'], True)
        self.calls.clear()
        self.installer.recover()
        self.installer.recover()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.installer.live.resolve(), release)

    def test_directory_fsync_after_unlink_does_not_recreate_or_rollback_terminal_record(self):
        release = self.fixture.platform_release()
        sync = self.helper.sync_dir

        def fail_cleanup(path):
            if path == self.installer.state and not self.installer.journal.exists():
                raise OSError('fixture cleanup directory fsync failure')
            return sync(path)
        with patch.object(self.helper, 'sync_dir', side_effect=fail_cleanup), \
                patch.object(self.installer, 'rollback') as rollback:
            with self.assertRaisesRegex(RuntimeError, 'finalization uncertain'):
                self.installer.activate(release)
            rollback.assert_not_called()
        self.assertFalse(self.installer.journal.exists())
        self.assertEqual(self.installer.live.resolve(), release)
        self.calls.clear()
        self.installer.recover()
        self.assertEqual(self.calls, [])

    def test_recovery_requires_an_exact_boolean_terminal_marker(self):
        for value in (None, False, 1, 'true'):
            with self.subTest(value=value):
                self.installer.persist(dict(self.transaction, finalized=value))
                with patch.object(self.installer, 'rollback') as rollback:
                    self.installer.recover()
                    rollback.assert_called_once()
        self.installer.persist(dict(self.transaction, finalized=True))
        self.calls.clear()
        with patch.object(self.installer, 'rollback') as rollback:
            self.installer.recover()
            rollback.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_error_before_terminal_boundary_still_rolls_back(self):
        release = self.fixture.platform_release()
        run = self.installer.run

        def fail_health(args):
            if '--finalize-bootstrap' in args:
                raise RuntimeError('fixture health failure')
            return run(args)
        with patch.object(self.installer, 'run', side_effect=fail_health), \
                patch.object(self.installer, 'rollback') as rollback:
            with self.assertRaisesRegex(RuntimeError, 'health failure'):
                self.installer.activate(release)
            rollback.assert_called_once()

    def test_completed_rollback_cleanup_is_not_replayed_during_recovery(self):
        self.installer.persist(self.transaction)
        unlink = Path.unlink

        def fail_cleanup(path, *args, **kwargs):
            if path == self.installer.journal and self.record().get('finalized') is True:
                raise OSError('fixture rollback journal cleanup failure')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', fail_cleanup):
            with self.assertRaises(OSError):
                self.installer.rollback(self.transaction)
        self.assertIs(self.record()['finalized'], True)
        self.assertEqual(self.installer.journal.stat().st_mode & 0o777, 0o600)
        self.calls.clear()
        self.installer.recover()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.installer.journal.exists())
