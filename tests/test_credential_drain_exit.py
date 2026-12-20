"""Credential drain distinguishes a provably exited task from denied live IO."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from opikvm.state import StateError, drain_credential_writers


class CredentialDrainExitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.proc = self.root / 'proc'
        self.entry = self.proc / '1234'
        (self.entry / 'fd').mkdir(parents=True)
        self.fd = self.entry / 'fd' / '0'
        self.fd.touch()
        self.helper = self.root / 'helper'
        self.readlink = os.readlink

    def denied(self, path, *args, **kwargs):
        if Path(path) == self.fd:
            raise PermissionError('fixture descriptor denied during task exit')
        return self.readlink(path, *args, **kwargs)

    def drain(self):
        with patch('opikvm.state.os.readlink', side_effect=self.denied):
            drain_credential_writers(self.helper, expected_uid=os.getuid(), proc=self.proc, timeout=.1)

    def test_denied_descriptor_of_a_zombie_or_dead_task_cannot_be_a_writer(self):
        for state in ('Z', 'X'):
            with self.subTest(state=state):
                (self.entry / 'stat').write_text('1234 (fixture process) ' + state + ' 0 0 0\n')
                self.drain()

    def test_denied_descriptor_of_live_or_unknown_task_fails_closed(self):
        for record in ('1234 (fixture) S 0 0 0\n', '1234 (fixture) R 0 0 0\n',
                       'not a process stat', '9999 (wrong identity) Z 0 0 0\n'):
            with self.subTest(record=record):
                (self.entry / 'stat').write_text(record)
                with self.assertRaisesRegex(StateError, 'Cannot safely inspect'):
                    self.drain()
        (self.entry / 'stat').unlink()
        with self.assertRaisesRegex(StateError, 'Cannot safely inspect'):
            self.drain()

    def test_process_disappearing_after_descriptor_denial_is_not_a_live_writer(self):
        readlink = self.readlink

        def disappear(path, *args, **kwargs):
            if Path(path) == self.fd:
                shutil.rmtree(self.entry)
                raise PermissionError('fixture process exited before fd inspection')
            return readlink(path, *args, **kwargs)
        with patch('opikvm.state.os.readlink', side_effect=disappear):
            drain_credential_writers(self.helper, expected_uid=os.getuid(), proc=self.proc, timeout=.1)

    def test_denied_fd_directory_requires_the_same_independent_exit_proof(self):
        listing = Path.iterdir

        def denied_directory(path):
            if path == self.entry / 'fd':
                raise PermissionError('fixture descriptor directory denied')
            return listing(path)
        for state in ('Z', 'R'):
            with self.subTest(state=state):
                (self.entry / 'stat').write_text('1234 (fixture) ' + state + ' 0 0 0\n')
                with patch.object(Path, 'iterdir', denied_directory):
                    if state == 'Z':
                        drain_credential_writers(self.helper, expected_uid=os.getuid(), proc=self.proc, timeout=.1)
                    else:
                        with self.assertRaisesRegex(StateError, 'Cannot safely inspect'):
                            drain_credential_writers(self.helper, expected_uid=os.getuid(), proc=self.proc, timeout=.1)
