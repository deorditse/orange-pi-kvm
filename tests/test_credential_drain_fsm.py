"""Private-tree credential drain races; no host /proc inspection required."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from opikvm import state
import test_rollback_previous_credentials as previous


class CredentialDrainFSMTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.proc = self.root / 'private-proc'
        self.proc.mkdir()
        self.entry = self.proc / '321'
        self.entry.mkdir()
        (self.entry / 'fd').mkdir()
        self.helper = self.root / 'helper'
        self.helper.write_text('fixture only')
        self.write_stat(b'S')
        self.clock = 0.0
        self.waits = 0

    def write_stat(self, status):
        (self.entry / 'stat').write_bytes(
            self.entry.name.encode('ascii') + b' (fixture worker) ' + status + b' 1 2 3\n')

    def tick(self, duration):
        self.assertGreater(duration, 0)
        self.clock += duration
        self.waits += 1
        self.assertLessEqual(self.waits, 4, 'drain exceeded bounded fixture deadline')

    def drain(self, on_wait=None, on_denial=None, timeout=0.1):
        original_iterdir = Path.iterdir
        original_exited = state._process_exited
        observations = []

        def iterdir(path):
            if path == self.entry / 'fd':
                if on_denial is not None:
                    on_denial()
                raise PermissionError('private PID fd teardown boundary')
            return original_iterdir(path)

        def exited(entry):
            result = original_exited(entry)
            observations.append(result)
            return result

        def wait(duration):
            self.tick(duration)
            if on_wait is not None:
                on_wait()

        with patch.object(Path, 'iterdir', iterdir), \
                patch.object(state, '_process_exited', exited), \
                patch.object(state.time, 'monotonic', lambda: self.clock), \
                patch.object(state.time, 'sleep', wait):
            state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                           proc=self.proc, timeout=timeout)
        return observations

    def test_denied_live_old_writer_remains_barrier_until_confirmed_gone(self):
        store = state.ApplianceStateStore(self.root / 'state.json')
        store.ensure()
        before = store.path.read_bytes()
        old = previous.OldHelperFixture(self, self.root / 'old', store.path)
        self.helper = old.helper
        replacement = old.helper.with_suffix('.deny')
        replacement.write_text('#!/bin/sh\nexit 75\n')
        replacement.chmod(0o750)
        os.replace(replacement, old.helper)
        self.entry.rename(self.proc / str(old.process.pid))
        self.entry = self.proc / str(old.process.pid)
        self.write_stat(b'S')
        (self.entry / 'fd' / '255').symlink_to(str(self.helper) + ' (deleted)')
        completed = []

        def finish_writer():
            self.assertEqual(self.waits, 1)
            self.assertIsNone(old.process.poll(), 'old writer must still be live at denial')
            self.assertEqual(store.path.read_bytes(), before, 'migration ran before writer drain')
            old.commit()
            self.assertEqual(old.process.returncode, 0)
            completed.append(True)

        def teardown_boundary():
            if completed:
                shutil.rmtree(self.entry)

        try:
            observations = self.drain(on_wait=finish_writer, on_denial=teardown_boundary)
        except state.StateError as exc:
            self.fail('transient PID denial must wait for terminal proof: ' + str(exc))
        self.assertEqual(observations, [False, True])
        self.assertEqual(completed, [True])
        store.ensure(lock_timeout=1)
        self.assertTrue(store.authenticate('operator', 'operator-new-password'))
        self.assertFalse(store.authenticate('admin', '12345678'))

    def test_persistent_live_fd_denial_times_out_without_success(self):
        with self.assertRaisesRegex(state.StateError, 'Cannot safely inspect') as error:
            self.drain()
        self.assertIsInstance(error.exception.__cause__, PermissionError)
        self.assertEqual(error.exception.__cause__.args, ('private PID fd teardown boundary',))
        self.assertEqual(self.clock, 0.1)
        self.assertEqual(self.waits, 2)
        self.assertFalse(state._process_exited(self.entry))

    def test_unknown_or_malformed_status_never_omits_denied_process(self):
        records = [b'', b'garbage', b'321 (fixture) ?', b'999 (fixture) Z',
                   b'321 (fixture) ZZ', b'321 fixture Z', b'x' * 4097, None]
        for record in records:
            with self.subTest(record_index=records.index(record)):
                self.clock = 0.0
                self.waits = 0
                if record is None:
                    (self.entry / 'stat').unlink()
                else:
                    (self.entry / 'stat').write_bytes(record)
                with self.assertRaisesRegex(state.StateError, 'Cannot safely inspect'):
                    self.drain()
                self.assertEqual(self.clock, 0.1)
                self.assertEqual(self.waits, 2)

    def test_denied_status_itself_remains_unknown_until_deadline(self):
        original_open = Path.open

        def open_stat(path, *args, **kwargs):
            if path == self.entry / 'stat':
                raise PermissionError('private PID stat denied')
            return original_open(path, *args, **kwargs)

        with patch.object(Path, 'open', open_stat):
            with self.assertRaisesRegex(state.StateError, 'Cannot safely inspect'):
                self.drain()
        self.assertEqual(self.waits, 2)

    def test_known_writer_timeout_keeps_drain_diagnostic_without_inspection_cause(self):
        (self.entry / 'fd' / '255').symlink_to(str(self.helper) + ' (deleted)')
        with patch.object(state.time, 'monotonic', lambda: self.clock), \
                patch.object(state.time, 'sleep', self.tick):
            with self.assertRaisesRegex(state.StateError, 'did not drain before deadline') as error:
                state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                               proc=self.proc, timeout=0.1)
        self.assertIsNone(error.exception.__cause__)
        self.assertEqual(self.clock, 0.1)

    def test_resolved_denial_does_not_replace_later_known_writer_timeout(self):
        (self.entry / 'fd' / '255').symlink_to(str(self.helper) + ' (deleted)')
        original_iterdir = Path.iterdir
        denied = []

        def iterdir(path):
            if path == self.entry / 'fd' and not denied:
                denied.append(True)
                raise PermissionError('transient inspection failure')
            return original_iterdir(path)

        with patch.object(Path, 'iterdir', iterdir), \
                patch.object(state.time, 'monotonic', lambda: self.clock), \
                patch.object(state.time, 'sleep', self.tick):
            with self.assertRaisesRegex(state.StateError, 'did not drain before deadline') as error:
                state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                               proc=self.proc, timeout=0.1)
        self.assertIsNone(error.exception.__cause__)
        self.assertEqual(denied, [True])
        self.assertEqual(self.waits, 2)

    def test_live_denial_retries_until_independently_observed_zombie(self):
        observations = self.drain(on_wait=lambda: self.write_stat(b'Z'))
        self.assertEqual(observations, [False, True])
        self.assertEqual(self.waits, 1)

    def test_terminal_status_allows_omission_without_wait(self):
        for status in (b'Z', b'X'):
            with self.subTest(status=status):
                self.write_stat(status)
                self.assertEqual(self.drain(), [True])
                self.assertEqual(self.waits, 0)

    def test_global_proc_denial_fails_closed_immediately(self):
        original_iterdir = Path.iterdir

        def iterdir(path):
            if path == self.proc:
                raise PermissionError('private global proc denied')
            return original_iterdir(path)

        with patch.object(Path, 'iterdir', iterdir):
            with self.assertRaisesRegex(state.StateError, 'Cannot safely inspect') as error:
                state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                               proc=self.proc, timeout=0.1)
        self.assertIsInstance(error.exception.__cause__, PermissionError)
        self.assertEqual(self.waits, 0)

    def test_nonpermission_fd_error_still_fails_closed(self):
        original_iterdir = Path.iterdir

        def iterdir(path):
            if path == self.entry / 'fd':
                raise OSError('private FD inspection I/O failure')
            return original_iterdir(path)

        with patch.object(Path, 'iterdir', iterdir):
            with self.assertRaisesRegex(state.StateError, 'Cannot safely inspect'):
                state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                               proc=self.proc, timeout=0.1)

    def test_fd_symlink_denial_uses_same_terminal_proof_barrier(self):
        fd = self.entry / 'fd' / '255'
        fd.symlink_to(str(self.helper) + ' (deleted)')
        original_readlink = os.readlink

        def readlink(path, *args, **kwargs):
            if Path(path) == fd:
                raise PermissionError('private FD link denied')
            return original_readlink(path, *args, **kwargs)

        def wait(duration):
            self.tick(duration)
            self.write_stat(b'Z')

        with patch.object(os, 'readlink', readlink), \
                patch.object(state.time, 'monotonic', lambda: self.clock), \
                patch.object(state.time, 'sleep', wait):
            state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                           proc=self.proc, timeout=0.1)
        self.assertEqual(self.waits, 1)

    def test_matching_deleted_helper_fd_is_still_a_barrier(self):
        fd = self.entry / 'fd' / '255'
        fd.symlink_to(str(self.helper) + ' (deleted)')

        def wait(duration):
            self.tick(duration)
            fd.unlink()

        with patch.object(state.time, 'monotonic', lambda: self.clock), \
                patch.object(state.time, 'sleep', wait):
            state.drain_credential_writers(self.helper, expected_uid=os.getuid(),
                                           proc=self.proc, timeout=0.1)
        self.assertEqual(self.waits, 1)

    def test_missing_status_requires_independent_process_absence(self):
        (self.entry / 'stat').unlink()
        self.assertFalse(state._process_exited(self.entry))
        shutil.rmtree(self.entry)
        self.assertTrue(state._process_exited(self.entry))


if __name__ == '__main__':
    unittest.main()
