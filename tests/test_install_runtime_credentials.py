"""Real state migration in disposable roots; platform commands never run."""
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import unittest

import test_install_runtime as installer_tests

ROOT = installer_tests.ROOT
load_helper = installer_tests.load_helper


class InstallerCredentialTests(unittest.TestCase):
    root: Path
    source: Path
    setUp = installer_tests.InstallerRuntimeTests.setUp
    git = installer_tests.InstallerRuntimeTests.git
    platform_release = installer_tests.InstallerRuntimeTests.platform_release

    def release_with_state(self):
        release = self.platform_release()
        for name in ('__init__.py', 'state.py'):
            shutil.copy2(ROOT / 'src/opikvm' / name, release / 'src/opikvm' / name)
        executable = release / '.venv/bin/python'
        executable.parent.mkdir(parents=True)
        executable.symlink_to(sys.executable)
        return release

    def store(self):
        from opikvm.state import ApplianceStateStore
        return ApplianceStateStore(self.root / 'etc/opikvm/state.json')

    def platform_runner(self, calls, on_web=None):
        def run(args):
            args = [str(x) for x in args]
            calls.append(args)
            if args[0].endswith('/.venv/bin/python'):
                from test_rollback_previous_credentials import fixture_migration_command
                return load_helper().PlatformInstall.system_command(fixture_migration_command(args, self.root))
            if args[-1:] == ['opikvm.service'] and 'restart' in args and on_web:
                on_web()
            return 'inactive' if 'is-active' in args else 'disabled' if 'is-enabled' in args else ''
        return run

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_quiesce_drains_actual_old_helper_before_migration(self):
        from test_rollback_previous_credentials import OldHelperFixture
        release = self.release_with_state()
        store = self.store()
        store.ensure()
        old = OldHelperFixture(self, self.root, store.path)
        calls, errors, timers = [], [], []
        runner = self.platform_runner(calls)
        def finish():
            try:
                old.commit()
            except BaseException as exc:
                errors.append(exc)
        def run(args):
            if str(args[0]).endswith('/.venv/bin/python'):
                self.assertEqual(old.helper.read_bytes(), b'#!/bin/sh\nexit 75\n')
                self.assertIn(['systemctl', '--job-mode=ignore-dependencies', 'stop', 'opikvm.service'], calls)
                timer = threading.Timer(0.1, finish)
                timers.append(timer)
                timer.start()
            return runner(args)
        try:
            load_helper().PlatformInstall(self.root, run=run, gid=os.getgid()).activate(release)
        finally:
            for timer in timers:
                timer.join(6)
        self.assertEqual(errors, [])
        self.assertTrue(store.authenticate('operator', 'operator-new-password'))
        self.assertFalse(store.authenticate('admin', '12345678'))
        self.assertEqual(old.helper.read_bytes(), (release / 'scripts/opikvm-helper.sh').read_bytes())

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_drain_timeout_restores_old_helper_and_active_web_without_migration(self):
        from opikvm.state import drain_credential_writers
        from test_rollback_previous_credentials import OldHelperFixture
        release = self.release_with_state()
        store = self.store()
        store.ensure()
        before = store.path.read_bytes()
        old = OldHelperFixture(self, self.root, store.path)
        live = self.root / 'opt/orange-pi-kvm'
        live.parent.mkdir(parents=True)
        live.symlink_to(self.source)
        calls = []
        runner = self.platform_runner(calls)
        def run(args):
            result = runner(args)
            if list(args) == ['systemctl', 'is-active', 'opikvm.service']:
                return 'active'
            return result
        installer = load_helper().PlatformInstall(self.root, run=run, gid=os.getgid())
        def bounded_drain(_release):
            self.assertEqual(old.helper.read_bytes(), b'#!/bin/sh\nexit 75\n')
            drain_credential_writers(old.helper, expected_uid=os.getuid(), proc=old.proc, timeout=0.05)
            self.fail('waiting old helper was not drained')
        installer.initialize_state = bounded_drain
        with self.assertRaisesRegex(RuntimeError, 'drain'):
            installer.activate(release)
        self.assertEqual(store.path.read_bytes(), before)
        self.assertEqual(old.helper.read_bytes(), old.original)
        self.assertEqual(old.helper.stat().st_mode & 0o777, 0o750)
        self.assertEqual(live.resolve(), self.source)
        self.assertIn(['systemctl', '--job-mode=ignore-dependencies', 'restart', 'opikvm.service'], calls)
        for call in calls:
            if set(call) & {'stop', 'restart'}:
                self.assertFalse(set(call) & {'opikvm-network.service', 'opikvm-gadget.service'})
            self.assertNotIn('reboot', call)

    def test_platform_commands_use_trusted_root_cwd(self):
        caller = self.root / 'caller'
        caller.mkdir()
        previous = Path.cwd()
        try:
            os.chdir(caller)
            actual = load_helper().PlatformInstall.system_command(
                [sys.executable, '-I', '-c', 'import os; print(os.getcwd())'])
        finally:
            os.chdir(previous)
        self.assertEqual(actual, '/')

    def test_activation_migrates_in_isolated_release_python_before_web_restart(self):
        release = self.release_with_state()
        store = self.store()
        saved = store.complete_onboarding('custom-admin', 'custom-password', 'custom-host')
        calls, observed = [], []
        def on_web():
            observed.append((store.load().password_hash, store.path.stat().st_mode & 0o777))
        load_helper().PlatformInstall(self.root, run=self.platform_runner(calls, on_web), gid=os.getgid()).activate(release)
        self.assertEqual(observed, [(saved.password_hash, 0o640)])
        migrations = [call for call in calls if call[0].endswith('/.venv/bin/python')]
        self.assertEqual(len(migrations), 1)
        self.assertEqual(migrations[0][1:3], ['-I', '-c'])
        self.assertEqual(store.load().username, 'custom-admin')
        self.assertEqual(store.load().hostname, 'custom-host')

    def test_migration_does_not_create_bytecode_in_release(self):
        release = self.release_with_state()
        installer = load_helper().PlatformInstall(self.root, run=self.platform_runner([]))
        installer.initialize_state(release)
        self.assertEqual(list(release.rglob('__pycache__')), [])

    def test_real_migration_matrix_is_idempotent_and_preserves_rollback_fields(self):
        from opikvm.state import ApplianceStateStore
        release = self.release_with_state()
        store = self.store()
        cases = [
            ('fresh', None, None, False, 'admin', '12345678'),
            ('legacy-unfinished', '123', '123', False, 'admin', '12345678'),
            ('custom-configured', 'operator', 'custom-password', True, 'operator', 'custom-password'),
            ('custom-incomplete', 'operator', 'custom-password', False, 'operator', 'custom-password'),
            ('weak-completed', 'admin', '12345678', True, 'admin', '12345678'),
            ('legacy-completed', '123', '123', True, '123', '123'),
        ]
        for label, username, password, complete, expected_user, expected_password in cases:
            with self.subTest(case=label):
                store.path.unlink(missing_ok=True)
                original_hash = None
                if username is not None:
                    salt = '12' * 16
                    original_hash = ApplianceStateStore._derive(password, salt)
                    value = dict(username=username, password_hash=original_hash, password_salt=salt,
                                 onboarding_complete=complete, hostname='preserved-host')
                    store.path.parent.mkdir(parents=True, exist_ok=True)
                    store.path.write_text(json.dumps(value))
                installer = load_helper().PlatformInstall(self.root, run=self.platform_runner([]), gid=os.getgid())
                installer.initialize_state(release)
                migrated = json.loads(store.path.read_text())
                self.assertEqual(migrated['username'], expected_user)
                self.assertTrue(store.authenticate(expected_user, expected_password))
                self.assertEqual(migrated['onboarding_complete'], label == 'custom-configured')
                self.assertEqual(set(('username', 'password_hash', 'password_salt', 'onboarding_complete', 'hostname')) - set(migrated), set())
                self.assertEqual(store.path.stat().st_mode & 0o777, 0o640)
                self.assertEqual(store.path.stat().st_uid, os.getuid())
                self.assertEqual(store.path.stat().st_gid, os.getgid())
                if username is not None:
                    self.assertEqual(migrated['hostname'], 'preserved-host')
                if username is not None and label != 'legacy-unfinished':
                    assert original_hash is not None
                    expected_hash = ('!' if password in {'123', '12345678'} else '') + original_hash
                    self.assertEqual(migrated['password_hash'], expected_hash)
                    self.assertEqual(store.load().password_hash, original_hash)
                first = store.path.read_bytes()
                installer.initialize_state(release)
                self.assertEqual(store.path.read_bytes(), first)

    def test_corrupt_state_fails_closed_before_candidate_web_starts(self):
        release = self.release_with_state()
        store = self.store()
        store.path.parent.mkdir(parents=True)
        store.path.write_bytes(b'{corrupt state')
        calls = []
        with self.assertRaises(RuntimeError):
            load_helper().PlatformInstall(self.root, run=self.platform_runner(calls)).activate(release)
        self.assertEqual(store.path.read_bytes(), b'{corrupt state')
        self.assertFalse((self.root / 'opt/orange-pi-kvm').exists())
        # With no previous active web, rollback has no candidate web to restart.
        self.assertFalse(any('restart' in call and call[-1:] == ['opikvm.service'] for call in calls))

    def test_password_commit_after_snapshot_survives_failed_activation_rollback(self):
        for commit_phase in (None, 'snapshot', 'health'):
            with self.subTest(commit_phase=commit_phase):
                # Each branch uses an independent disposable root and release.
                fixture = InstallerCredentialTests('test_platform_commands_use_trusted_root_cwd')
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                release = fixture.release_with_state()
                store = fixture.store()
                store.ensure()
                live = fixture.root / 'opt/orange-pi-kvm'
                live.parent.mkdir(parents=True)
                live.symlink_to(fixture.source)
                preserved = {}
                for name in ('etc/NetworkManager/system-connections/resume-wifi.nmconnection',
                             'etc/ssh/sshd_config', 'etc/opikvm/tls.key',
                             'var/lib/tailscale/tailscaled.state', 'etc/opikvm/video.json'):
                    path = fixture.root / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(('preserved ' + name).encode())
                    preserved[path] = path.read_bytes()
                calls = []
                runner = fixture.platform_runner(calls)
                installer = load_helper().PlatformInstall(fixture.root, gid=os.getgid())
                committed = []
                persist = installer.persist
                def persist_and_commit(transaction):
                    persist(transaction)
                    if commit_phase == 'snapshot' and not committed:
                        committed.append(store.complete_onboarding('saved-admin', 'saved-password', 'saved-host'))
                installer.persist = persist_and_commit
                def run(args):
                    if '--finalize-bootstrap' in args:
                        journal = json.loads(installer.journal.read_text())
                        self.assertNotIn('/etc/opikvm/state.json', journal['platform'])
                        if commit_phase == 'health':
                            committed.append(store.complete_onboarding('saved-admin', 'saved-password', 'saved-host'))
                        raise RuntimeError('candidate health failure')
                    return runner(args)
                installer.run = run
                with self.assertRaisesRegex(RuntimeError, 'candidate health failure'):
                    installer.activate(release)
                self.assertEqual(live.resolve(), fixture.source)
                self.assertFalse(installer.journal.exists())
                for path, data in preserved.items():
                    self.assertEqual(path.read_bytes(), data)
                if commit_phase:
                    self.assertEqual(store.load().password_hash, committed[0].password_hash)
                    self.assertEqual(store.path.stat().st_mode & 0o777, 0o640)
                    self.assertTrue(store.authenticate('saved-admin', 'saved-password'))
                    self.assertFalse(store.authenticate('admin', '12345678'))
                    self.assertFalse(store.authenticate('123', '123'))
                    self.assertTrue(json.loads(store.path.read_text())['onboarding_complete'])
                else:
                    self.assertFalse(json.loads(store.path.read_text())['onboarding_complete'])
                for call in calls:
                    self.assertNotIn('reboot', call)
                    if set(call) & {'start', 'restart', 'stop'}:
                        self.assertFalse(set(call) & {'opikvm-network.service', 'opikvm-gadget.service'})


if __name__ == '__main__':
    unittest.main()
