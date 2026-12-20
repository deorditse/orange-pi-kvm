"""Disposable filesystem/Git integration tests; no root or board access."""
import fcntl
import importlib.util
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/install_runtime.py'


def load_helper():
    if not HELPER.exists():
        raise AssertionError('installer runtime helper is not implemented')
    spec = importlib.util.spec_from_file_location('install_runtime', HELPER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InstallerRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'source'
        self.source.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Installer fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.source / 'requirements.txt').write_text('')
        (self.source / 'tracked.txt').write_text('tracked bytes\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        self.sha = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.source), *args], text=True)

    def test_exact_sha_stage_builds_real_venv_at_final_path(self):
        helper = load_helper()
        release = helper.stage_release(self.source, self.root / 'releases', prepare=True)
        self.assertEqual(release.name, self.sha)
        self.assertEqual((release / 'tracked.txt').read_bytes(), b'tracked bytes\n')
        self.assertFalse((release / '.git').exists())
        executable = release / '.venv/bin/python'
        prefix = subprocess.check_output([str(executable), '-c', 'import sys; print(sys.prefix)'], text=True).strip()
        self.assertEqual(Path(prefix), release / '.venv')
        # Long supported temporary paths use pip's /bin/sh trampoline rather
        # than a direct Python shebang. Exercise the installed entrypoint.
        pip = subprocess.check_output([str(release / '.venv/bin/pip'), '--version'], text=True)
        self.assertIn(str(release / '.venv'), pip)

    def test_dirty_source_is_rejected_without_staging(self):
        helper = load_helper()
        (self.source / 'tracked.txt').write_text('uncommitted')
        with self.assertRaisesRegex(RuntimeError, 'clean'):
            helper.stage_release(self.source, self.root / 'releases', prepare=False)
        self.assertFalse((self.root / 'releases' / self.sha).exists())

    def test_all_direct_release_service_entrypoints_remain_executable_after_archive(self):
        entrypoints = {'scripts/reset_setup.sh'}
        for unit in (ROOT/'systemd').glob('*.service'):
            for line in unit.read_text().splitlines():
                if line.startswith(('ExecStart=', 'ExecStop=')):
                    executable = shlex.split(line.split('=', 1)[1])[0]
                    if executable.startswith('/opt/orange-pi-kvm/scripts/'):
                        entrypoints.add(executable.removeprefix('/opt/orange-pi-kvm/'))
        for relative in entrypoints:
            target = self.source/relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT/relative, target)
        self.git('add', '.')
        self.git('commit', '-qm', 'real service entrypoints')
        release = load_helper().stage_release(self.source, self.root/'releases', prepare=False)
        for relative in entrypoints:
            self.assertTrue((release/relative).stat().st_mode & 0o111, relative+' is not executable after Git archive staging')

    def test_preparation_does_not_import_modules_from_callers_working_directory(self):
        helper = load_helper()
        caller = self.root/'caller'
        caller.mkdir()
        marker = self.root/'hijacked'
        for module in ['venv.py', 'pip.py']:
            (caller/module).write_text('from pathlib import Path\nPath('+repr(str(marker))+').write_text("hijacked")\n')
        old = Path.cwd()
        os.chdir(caller)
        try:
            try:
                release = helper.stage_release(self.source, self.root/'releases')
            except Exception:
                self.assertFalse(marker.exists(), 'privileged installer imported a module from the caller cwd')
                raise
            self.assertTrue((release/'.venv/bin/python').exists())
            self.assertFalse(marker.exists())
        finally:
            os.chdir(old)

    def platform_release(self):
        release = self.root / 'releases' / self.sha
        (self.root / 'etc').mkdir(exist_ok=True)
        (self.root / 'etc/opikvm.env').write_bytes(b'default fixture env\n')
        for folder in ('src/opikvm', 'scripts', 'systemd'):
            (release / folder).mkdir(parents=True, exist_ok=True)
        for path in ('src/opikvm/updater.py', 'scripts/opikvm-update',
                     'src/opikvm/tls_lifecycle.py', 'scripts/opikvm-tls',
                     'scripts/opikvm-helper.sh', 'scripts/90-opikvm-update'):
            (release / path).write_text('fixture ' + path)
        for path in (ROOT / 'systemd').iterdir():
            (release / 'systemd' / path.name).write_bytes(path.read_bytes())
        return release

    def test_activation_preserves_configuration_and_enables_only_after_finalize(self):
        helper = load_helper()
        release = self.platform_release()
        etc = self.root / 'etc'
        (etc / 'opikvm').mkdir(parents=True, exist_ok=True)
        preserved = {'opikvm.env': b'custom env credentials\n',
                     'opikvm/tls.key': b'existing TLS', 'opikvm/state.json': b'existing state',
                     'opikvm-update.json': b'{"repository":"https://example.invalid/repo.git"}'}
        for name, value in preserved.items():
            (etc / name).write_bytes(value)
        (etc / 'opikvm-update.json').chmod(0o600)
        calls = []
        def run(args):
            calls.append([str(x) for x in args])
            return 'disabled\n' if 'is-enabled' in args else ''
        helper.PlatformInstall(self.root, run=run).activate(release)
        self.assertEqual((self.root / 'opt/orange-pi-kvm').resolve(), release)
        for name, value in preserved.items():
            target = etc / ('opikvm/runtime.env' if name == 'opikvm.env' else name)
            self.assertEqual(target.read_bytes(), value)
        self.assertEqual((etc / 'opikvm-update.json').stat().st_mode & 0o777, 0o644)
        finalize = calls.index(['/usr/local/sbin/opikvm-update', '--finalize-bootstrap'])
        enable = next(i for i, call in enumerate(calls) if 'enable' in call and 'opikvm-update.service' in call)
        self.assertLess(finalize, enable)
        self.assertTrue((etc / 'NetworkManager/dispatcher.d/90-opikvm-update').exists())
        sudoers = (etc / 'sudoers.d/opikvm').read_text()
        self.assertNotIn('/usr/local/sbin/opikvm-helper *', sudoers)
        self.assertIn('opikvm-helper transaction-status ', sudoers)
        self.assertIn('opikvm-helper transaction-latest', sudoers)
        self.assertEqual((etc / 'opikvm/transactions').stat().st_mode & 0o777, 0o700)

    def test_failed_health_restores_legacy_directory_platform_modes_and_symlinks(self):
        helper = load_helper()
        release = self.platform_release()
        live = self.root / 'opt/orange-pi-kvm'
        live.mkdir(parents=True)
        (live / 'legacy').write_text('legacy app')
        unit = self.root / 'etc/systemd/system/opikvm.service'
        unit.parent.mkdir(parents=True)
        unit.write_text('old unit')
        unit.chmod(0o600)
        enabled = self.root / 'etc/nginx/sites-enabled'
        enabled.mkdir(parents=True)
        (enabled / 'default').symlink_to('../sites-available/default')
        def run(args):
            if '--finalize-bootstrap' in args:
                raise RuntimeError('health failed')
            return 'disabled\n' if 'is-enabled' in args else ''
        with self.assertRaisesRegex(RuntimeError, 'health failed'):
            helper.PlatformInstall(self.root, run=run).activate(release)
        self.assertFalse(live.is_symlink())
        self.assertEqual((live / 'legacy').read_text(), 'legacy app')
        self.assertEqual(unit.read_text(), 'old unit')
        self.assertEqual(unit.stat().st_mode & 0o777, 0o600)
        self.assertEqual(os.readlink(enabled / 'default'), '../sites-available/default')
        self.assertFalse((enabled / 'opikvm').exists())
        self.assertFalse((self.root / 'etc/NetworkManager/dispatcher.d/90-opikvm-update').exists())

    def test_updater_stays_masked_on_disk_until_health_commits(self):
        helper = load_helper()
        release = self.platform_release()
        unit = self.root / 'etc/systemd/system/opikvm-update.service'
        def run(args):
            if '--finalize-bootstrap' in args:
                self.assertTrue(unit.is_symlink(), 'updater can be triggered before health finalization')
                self.assertEqual(os.readlink(unit), '/dev/null')
            return 'disabled' if 'is-enabled' in args else ''
        helper.PlatformInstall(self.root, run=run).activate(release)
        self.assertFalse(unit.is_symlink())
        self.assertEqual(unit.read_bytes(), (release / 'systemd/opikvm-update.service').read_bytes())

    def test_upgrade_does_not_start_or_restart_existing_network_or_hid(self):
        helper = load_helper()
        release = self.platform_release()
        live = self.root / 'opt/orange-pi-kvm'
        live.parent.mkdir(parents=True)
        live.symlink_to(self.source)
        calls = []
        def run(args):
            calls.append(args)
            return 'disabled' if 'is-enabled' in args else ''
        helper.PlatformInstall(self.root, run=run).activate(release)
        for call in calls:
            if set(call) & {'start', 'restart', 'stop'}:
                self.assertNotIn('opikvm-network.service', call)
                self.assertNotIn('opikvm-gadget.service', call)
        for unit in ('opikvm.service', 'opikvm-video.service'):
            self.assertIn(['systemctl', '--job-mode=ignore-dependencies', 'restart', unit], calls)

    def test_environment_migrates_without_changing_bytes_and_rolls_back_alias(self):
        helper = load_helper()
        release = self.platform_release()
        env = self.root / 'etc/opikvm.env'
        env.parent.mkdir(parents=True, exist_ok=True)
        env.write_bytes(b'KVM_CUSTOM="spaces # unchanged"\n')
        env.chmod(0o640)
        def run(args):
            if '--finalize-bootstrap' in args:
                self.assertTrue(env.is_symlink())
                # Absolute target is deliberate in deployed /etc; fixtures read
                # through the disposable root rather than host /etc.
                self.assertEqual(os.readlink(env), '/etc/opikvm/runtime.env')
                runtime = self.root / 'etc/opikvm/runtime.env'
                self.assertEqual(runtime.read_bytes(), b'KVM_CUSTOM="spaces # unchanged"\n')
                raise RuntimeError('health failed')
            return 'disabled' if 'is-enabled' in args else ''
        with self.assertRaisesRegex(RuntimeError, 'health failed'):
            helper.PlatformInstall(self.root, run=run).activate(release)
        self.assertFalse(env.is_symlink())
        self.assertEqual(env.read_bytes(), b'KVM_CUSTOM="spaces # unchanged"\n')
        self.assertFalse((self.root / 'etc/opikvm/runtime.env').exists())

    def test_existing_runtime_environment_is_never_overwritten(self):
        helper = load_helper()
        release = self.platform_release()
        runtime = self.root / 'etc/opikvm/runtime.env'
        runtime.parent.mkdir(parents=True)
        runtime.write_bytes(b'preserved runtime\n')
        (self.root / 'etc/opikvm.env').write_bytes(b'legacy env\n')
        helper.PlatformInstall(self.root, run=lambda args: 'disabled' if 'is-enabled' in args else '').activate(release)
        self.assertEqual(runtime.read_bytes(), b'preserved runtime\n')
        self.assertEqual(runtime.stat().st_mode & 0o777, 0o640)

    def test_shell_delegates_tracked_staging_and_transactional_activation(self):
        text = (ROOT / 'scripts/install.sh').read_text()
        self.assertIn('install_runtime.py" revision "$SOURCE_DIR"', text)
        self.assertIn('install_runtime.py" stage "$SOURCE_DIR"', text)
        self.assertIn('install_runtime.py" activate "$INSTALL_DIR"', text)
        self.assertNotIn('initial-XXXXXXXX', text)
        self.assertNotIn('cp -a "$SOURCE_DIR/src"', text)
        self.assertNotIn('sudo reboot', text)
        self.assertIn('--no-upgrade', text)

    def test_revision_cli_resolves_exact_commit_and_rejects_dirty_tree(self):
        result = subprocess.run([sys.executable, '-I', str(HELPER), 'revision', str(self.source)],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), self.sha)
        (self.source / 'tracked.txt').write_text('dirty')
        result = subprocess.run([sys.executable, '-I', str(HELPER), 'revision', str(self.source)],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_partial_enable_failure_restores_last_good_and_enable_links(self):
        helper = load_helper()
        release = self.platform_release()
        live = self.root / 'opt/orange-pi-kvm'
        live.parent.mkdir(parents=True)
        live.symlink_to(self.source)
        state = self.root / 'var/lib/opikvm-update'
        state.mkdir(parents=True)
        good = state / 'last-good.json'
        good.write_bytes(b'old last good\n')
        wants = self.root / 'etc/systemd/system/multi-user.target.wants/opikvm-update.service'
        def run(args):
            if '--finalize-bootstrap' in args:
                good.write_bytes(b'candidate last good\n')
            if 'enable' in args and 'opikvm-update.service' in args:
                wants.parent.mkdir(parents=True, exist_ok=True)
                wants.symlink_to('/etc/systemd/system/opikvm-update.service')
                raise RuntimeError('enable failed')
            if 'disable' in args and not (self.root / ('etc/systemd/system/' + args[-1])).exists():
                raise RuntimeError('unit does not exist')
            return 'not-found' if 'is-enabled' in args else ''
        with self.assertRaisesRegex(RuntimeError, 'enable failed'):
            helper.PlatformInstall(self.root, run=run).activate(release)
        self.assertEqual(live.resolve(), self.source)
        self.assertEqual(good.read_bytes(), b'old last good\n')
        self.assertFalse(wants.is_symlink())
        self.assertFalse((state / 'installer-transaction.json').exists())

    def test_first_install_starts_stack_but_never_rebinds_an_existing_gadget(self):
        helper = load_helper()
        release = self.platform_release()
        udc = self.root / 'sys/kernel/config/usb_gadget/opikvm/UDC'
        udc.parent.mkdir(parents=True)
        udc.write_text('existing-controller')
        calls = []
        def run(args):
            calls.append(args)
            return 'not-found' if 'is-enabled' in args else ''
        helper.PlatformInstall(self.root, run=run).activate(release)
        self.assertNotIn(['systemctl', '--job-mode=ignore-dependencies', 'start', 'opikvm-gadget.service'], calls)
        for unit in ('opikvm-network.service', 'opikvm-tailscale.service'):
            self.assertIn(['systemctl', '--job-mode=ignore-dependencies', 'start', unit], calls)

    def test_existing_recovery_unit_is_not_restarted_with_network_dependents(self):
        helper = load_helper()
        release = self.platform_release()
        live = self.root / 'opt/orange-pi-kvm'
        live.parent.mkdir(parents=True)
        live.symlink_to(self.source)
        def run(args):
            if 'restart' in args and 'opikvm-update-recover.service' in args:
                raise AssertionError('restart of Requires dependency can restart Wi-Fi/HID')
            return 'active' if 'is-active' in args else 'disabled' if 'is-enabled' in args else ''
        helper.PlatformInstall(self.root, run=run).activate(release)

    def test_restrictive_installer_umask_does_not_hide_release_or_venv_from_runtime(self):
        helper = load_helper()
        previous = os.umask(0o077)
        try:
            release = helper.stage_release(self.source, self.root / 'releases', prepare=True)
        finally:
            os.umask(previous)
        for path in (release.parent, release, release / '.venv', release / '.venv/bin', release / 'tracked.txt'):
            self.assertTrue(path.stat().st_mode & 0o004, str(path) + ' not readable to service user')
            if path.is_dir():
                self.assertTrue(path.stat().st_mode & 0o001, str(path) + ' not traversable')

    def test_network_lock_is_root_only_and_existing_inode_is_preserved(self):
        helper = load_helper()
        release = self.platform_release()
        lock = self.root / 'run/opikvm-network.lock'
        lock.parent.mkdir(parents=True)
        lock.write_text('do not replace active flock inode')
        inode = lock.stat().st_ino
        helper.PlatformInstall(self.root, run=lambda args: 'disabled' if 'is-enabled' in args else '').activate(release)
        self.assertEqual(lock.stat().st_ino, inode)
        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)

    def test_updater_lock_covers_final_enable_and_rollback_window(self):
        helper = load_helper()
        release = self.platform_release()
        def run(args):
            if 'enable' in args:
                with (self.root / 'var/lib/opikvm-update/update.lock').open('a') as lock:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return 'disabled' if 'is-enabled' in args else ''
        helper.PlatformInstall(self.root, run=run).activate(release)

    def test_incomplete_rollback_keeps_private_journal_for_explicit_recovery(self):
        helper = load_helper()
        release = self.platform_release()
        checks = []
        def run(args):
            if '--finalize-bootstrap' in args:
                raise RuntimeError('health failed')
            if args == ['nginx', '-t']:
                checks.append(True)
                if len(checks) > 1:
                    raise RuntimeError('rollback nginx check failed')
            return 'not-found' if 'is-enabled' in args else ''
        installer = helper.PlatformInstall(self.root, run=run)
        with self.assertRaisesRegex(RuntimeError, 'rollback incomplete'):
            installer.activate(release)
        self.assertTrue(installer.journal.exists())
        self.assertEqual(installer.journal.stat().st_mode & 0o777, 0o600)
        recovered = helper.PlatformInstall(self.root, run=lambda args: '')
        recovered.recover()
        self.assertFalse(recovered.journal.exists())

    def test_missing_legacy_backup_fails_closed_instead_of_claiming_rollback(self):
        helper = load_helper()
        release = self.platform_release()
        live = self.root / 'opt/orange-pi-kvm'
        live.mkdir(parents=True)
        (live / 'legacy').write_bytes(b'old app')
        def run(args):
            if '--finalize-bootstrap' in args:
                for backup in release.parent.glob('legacy-*'):
                    shutil.rmtree(backup)
                raise RuntimeError('health failed')
            return 'disabled' if 'is-enabled' in args else ''
        installer = helper.PlatformInstall(self.root, run=run)
        with self.assertRaisesRegex(RuntimeError, 'rollback incomplete'):
            installer.activate(release)
        self.assertTrue(installer.journal.exists())


if __name__ == '__main__':
    unittest.main()
