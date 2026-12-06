"""Pinned actual prior-release compatibility; never touches installed runtime."""
import ast
import base64
import json
import os
import shlex
import threading
import time
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from fastapi import HTTPException
from starlette.requests import Request
from opikvm.state import ApplianceStateStore

ROOT = Path(__file__).resolve().parents[1]
# Pin the actual pre-change release; HEAD will advance when this fix is committed.
PREVIOUS_REVISION = '8ed5d94'


def previous_module(name):
    source = subprocess.check_output(['git', 'show', PREVIOUS_REVISION + ':src/opikvm/' + name + '.py'], cwd=str(ROOT), text=True)
    module = types.ModuleType('_previous_credential_' + name)
    sys.modules[module.__name__] = module
    exec(compile(source, '<previous-' + name + '>', 'exec'), module.__dict__)
    return module


def previous_guard(store):
    source = subprocess.check_output(['git', 'show', PREVIOUS_REVISION + ':src/opikvm/app.py'], cwd=str(ROOT), text=True)
    tree = ast.parse(source)
    guard = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'require')
    namespace = dict(Request=Request, HTTPException=HTTPException, state_store=store,
                     auth=previous_module('auth').BasicAuth(verifier=store.authenticate))
    exec(compile(ast.Module(body=[guard], type_ignores=[]), '<previous-app-guard>', 'exec'), namespace)
    # These are the actual prior routes that rely on require, not configured guard.
    for name in ('stream', 'update_video', 'restart_service', 'reboot'):
        route = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == name)
        assert isinstance(route.body[0], ast.Expr) and route.body[0].value.func.id == 'require'
    return namespace['require']


def fixture_migration_command(args, root):
    """Expose only fixture-owned real processes to an unprivileged migration.

    Production root scans all trusted-UID processes and fails closed on denial.
    A user test cannot inspect non-dumpable sshd peers with the same UID.
    """
    args = [str(arg) for arg in args]
    if '-c' in args:
        index = args.index('-c') + 1
        call = 'drain_credential_writers(sys.argv[5], expected_uid=int(sys.argv[3]))'
        if call in args[index]:
            proc = Path(root) / 'fixture-proc'
            proc.mkdir(exist_ok=True)
            replacement = call[:-1] + ', proc=__import__("pathlib").Path(' + repr(str(proc)) + '))'
            args[index] = args[index].replace(call, replacement)
    return args


class OldHelperFixture:
    """Real prior bash script + real prior StateStore, relocated into a temp root.

    Only the interpreter adapter and ownership commands are platform shims. The
    supported non-exec bash/Python lifetime and credential writer are unchanged.
    """
    def __init__(self, case, root, state_path):
        self.root, self.state_path = Path(root), Path(state_path)
        self.helper = self.root / 'usr/local/sbin/opikvm-helper'
        self.helper.parent.mkdir(parents=True, exist_ok=True)
        self.release = self.root / 'old-release'
        self.bin = self.release / '.venv/bin'
        self.bin.mkdir(parents=True)
        self.ready = self.root / 'old-writer-ready'
        old_source = subprocess.check_output(['git', 'show', PREVIOUS_REVISION + ':src/opikvm/state.py'],
                                              cwd=str(ROOT), text=True)
        (self.release / 'old_state.py').write_text(old_source)
        writer = self.release / 'writer.py'
        writer.write_text('import sys, json\nfrom pathlib import Path\n'
            + 'sys.path.insert(0, ' + repr(str(self.release)) + ')\n'
            + 'from old_state import ApplianceStateStore\n'
            + 'Path(' + repr(str(self.ready)) + ').touch()\n'
            + 'payload = json.load(sys.stdin)\n'
            + 'ApplianceStateStore(' + repr(str(state_path)) + ').complete_onboarding('
            + 'payload["username"], payload["password"], payload["hostname"])\n')
        python = self.bin / 'python'
        python.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable)
                          + ' -I -B ' + shlex.quote(str(writer)) + '\n')
        python.chmod(0o755)
        for name in ('chown', 'chmod'):
            command = self.bin / name
            command.write_text('#!/bin/sh\nexit 0\n')
            command.chmod(0o755)
        script = subprocess.check_output(['git', 'show', PREVIOUS_REVISION + ':scripts/opikvm-helper.sh'],
                                         cwd=str(ROOT), text=True)
        script = script.replace('/opt/orange-pi-kvm', str(self.release)).replace(
            '/etc/opikvm/state.json', str(state_path))
        self.helper.write_text(script)
        self.helper.chmod(0o750)
        self.original = self.helper.read_bytes()
        env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'])
        self.process = subprocess.Popen(['/bin/bash', str(self.helper), 'complete-state'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd='/')
        case.addCleanup(self.close)
        self.proc = self.root / 'fixture-proc'
        self.proc.mkdir(exist_ok=True)
        (self.proc / str(self.process.pid)).symlink_to('/proc/' + str(self.process.pid), target_is_directory=True)
        deadline = time.monotonic() + 5
        while not self.ready.exists():
            if self.process.poll() is not None or time.monotonic() >= deadline:
                raise AssertionError('actual old helper did not reach credential input')
            time.sleep(0.01)

    def commit(self):
        payload = dict(username='operator', password='operator-new-password', hostname='operator-host')
        output = self.process.communicate(json.dumps(payload).encode(), timeout=5)
        if self.process.returncode:
            raise AssertionError('old helper failed: ' + repr(output))

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate()


class PreviousReleaseCredentialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ApplianceStateStore(Path(temp.name) / 'state.json')
        self.old = previous_module('state').ApplianceStateStore(self.store.path)

    def request(self, username, password):
        value = base64.b64encode((username + ':' + password).encode())
        return Request({'type': 'http', 'headers': [(b'authorization', b'Basic ' + value)],
                        'client': ('192.168.0.10', 10000)})

    def test_actual_previous_reader_and_route_guards_reject_all_unrotated_factory_states(self):
        for username, password, complete in [(user, secret, done)
                for user in ('123', 'admin', 'custom-weak')
                for secret in ('123', '12345678') for done in (False, True)]:
            with self.subTest(username=username, complete=complete):
                salt = '12' * 16
                self.store.path.write_text(json.dumps(dict(username=username,
                    password_hash=self.store._derive(password, salt), password_salt=salt,
                    onboarding_complete=complete, hostname='preserved-host')))
                mode = 0o640 if complete else 0o600
                self.store.path.chmod(mode)
                state = self.store.ensure()
                expected = ('admin', '12345678') if (username, password, complete) == ('123', '123', False) else (username, password)
                self.assertEqual(self.store.path.stat().st_mode & 0o777, mode)
                self.assertNotIn('password', json.loads(self.store.path.read_text()))
                if expected == (username, password):
                    self.assertEqual(state.password_hash, self.store._derive(password, salt))
                    self.assertEqual(state.password_salt, salt)
                self.assertTrue(self.store.authenticate(*expected))
                self.assertFalse(state.onboarding_complete)
                self.assertFalse(self.old.authenticate(*expected), 'old release authenticates factory credentials')
                with self.assertRaises(HTTPException):
                    previous_guard(self.old)(self.request(*expected))
                first = self.store.path.read_bytes()
                self.store.ensure()
                self.assertEqual(self.store.path.read_bytes(), first)

    def test_quarantine_rejects_incoherent_serialization_without_repair(self):
        from opikvm.state import StateError
        salt = '12' * 16
        weak = self.store._derive('12345678', salt)
        strong = self.store._derive('operator-new-password', salt)
        for digest, complete, version in [('!' + weak, True, 2), ('!' + weak, False, 1),
                ('!' + strong, False, 2), ('!!' + weak, False, 2), ('!bad', False, 2)]:
            with self.subTest(complete=complete, version=version, digest_length=len(digest)):
                self.store.path.write_text(json.dumps(dict(username='admin', password_hash=digest,
                    password_salt=salt, onboarding_complete=complete, hostname='preserved-host',
                    schema_version=version)))
                before = self.store.path.read_bytes()
                with self.assertRaises(StateError):
                    self.store.ensure()
                self.assertEqual(self.store.path.read_bytes(), before)
                self.assertFalse(self.old.authenticate('admin', '12345678'))

    def test_actual_previous_writer_is_not_serialized_by_new_lock(self):
        """The lifecycle barrier, NOT ensure's flock alone, must protect migration."""
        source = subprocess.check_output(['git', 'show', PREVIOUS_REVISION + ':src/opikvm/state.py'],
                                         cwd=str(ROOT), text=True)
        with self.store.credential_lock():
            subprocess.run([sys.executable, '-I', '-B', '-c',
                'import sys, types; '
                'm = types.ModuleType("old_writer"); sys.modules[m.__name__] = m; '
                'exec(compile(sys.argv[1], "<actual-old-state>", "exec"), m.__dict__); '
                'm.ApplianceStateStore(sys.argv[2]).complete_onboarding('
                '"operator", "operator-new-password", "operator-host")',
                source, str(self.store.path)], cwd='/', check=True, timeout=5)
        self.assertTrue(self.store.authenticate('operator', 'operator-new-password'))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_old_helper_timeout_denies_new_entries_without_migrating(self):
        from opikvm.state import StateError, drain_credential_writers
        self.store.ensure()
        original_state = self.store.path.read_bytes()
        old = OldHelperFixture(self, self.store.path.parent, self.store.path)
        replacement = old.helper.with_suffix('.deny')
        replacement.write_text('#!/bin/sh\nexit 75\n')
        replacement.chmod(0o750)
        os.replace(replacement, old.helper)
        self.assertIn(str(old.helper) + ' (deleted)',
                      [os.readlink(fd) for fd in (Path('/proc') / str(old.process.pid) / 'fd').iterdir()])
        self.assertEqual(subprocess.run([str(old.helper), 'complete-state'], cwd='/').returncode, 75)
        with self.assertRaises(StateError):
            drain_credential_writers(old.helper, expected_uid=os.getuid(), proc=old.proc, timeout=0.05)
        self.assertEqual(self.store.path.read_bytes(), original_state)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_drain_preserves_actual_old_writer_password_before_migration(self):
        from opikvm.state import drain_credential_writers
        self.store.ensure()
        old = OldHelperFixture(self, self.store.path.parent, self.store.path)
        replacement = old.helper.with_suffix('.deny')
        replacement.write_text('#!/bin/sh\nexit 75\n')
        replacement.chmod(0o750)
        os.replace(replacement, old.helper)
        errors = []
        def finish():
            try:
                old.commit()
            except BaseException as exc:
                errors.append(exc)
        timer = threading.Timer(0.1, finish)
        timer.start()
        try:
            drain_credential_writers(old.helper, expected_uid=os.getuid(), proc=old.proc, timeout=5)
            self.store.ensure(lock_timeout=1)
        finally:
            timer.join(6)
        self.assertFalse(timer.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(self.store.authenticate('operator', 'operator-new-password'))
        self.assertFalse(self.store.authenticate('admin', '12345678'))
        self.assertTrue(self.old.authenticate('operator', 'operator-new-password'))

    def test_migration_lock_has_a_bounded_deadline(self):
        from opikvm.state import StateError
        with self.store.credential_lock():
            with self.assertRaisesRegex(StateError, 'deadline'):
                self.store.ensure(lock_timeout=0.01)

    def test_writer_inspection_permission_denial_fails_closed(self):
        from unittest.mock import patch
        from opikvm.state import StateError, drain_credential_writers
        with patch.object(Path, 'iterdir', side_effect=PermissionError('fixture proc denied')):
            with self.assertRaisesRegex(StateError, 'Cannot safely inspect'):
                drain_credential_writers(self.store.path.parent / 'helper', expected_uid=os.getuid())

    def test_actual_previous_reader_preserves_custom_and_final_replacement(self):
        for username, password in [('operator', 'custom-password'), ('final-admin', 'final-password')]:
            self.store.complete_onboarding(username, password, 'custom-host')
            self.store.ensure()
            self.assertTrue(self.old.authenticate(username, password))
            previous_guard(self.old)(self.request(username, password))
        self.assertFalse(self.old.authenticate('operator', 'custom-password'))
        self.assertFalse(self.store.authenticate('operator', 'custom-password'))
