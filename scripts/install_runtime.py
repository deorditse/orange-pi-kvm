#!/usr/bin/env python3
"""Explicit installer support. Linux production paths; disposable-root testable.

This is NOT the automatic updater. Only run from a reviewed installer checkout.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


def command(args):
    return subprocess.check_output([str(x) for x in args], text=True, cwd='/')


def source_revision(source):
    def git(*args):
        return command(['git', '-c', 'safe.directory=' + str(source), '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
                        '-C', source, *args]).strip()
    revision = git('rev-parse', '--verify', 'HEAD^{commit}')
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise RuntimeError('installer requires a full tracked SHA')
    if git('status', '--porcelain', '--untracked-files=all'):
        raise RuntimeError('installer requires a clean committed source tree')
    tree = git('ls-tree', '-r', revision)
    if any(line.startswith(('120000', '160000')) or line.split('\t')[-1] == '.gitmodules'
           for line in tree.splitlines()):
        raise RuntimeError('source symlinks/submodules are unsupported')
    return revision


def stage_release(source, releases, prepare=True):
    source, releases = Path(source), Path(releases)
    revision = source_revision(source)
    releases.mkdir(parents=True, exist_ok=True)
    releases.chmod(0o755)
    release = releases / revision
    # An existing path may be current/last-good. Never overwrite or remove it.
    if release.exists() or release.is_symlink():
        raise RuntimeError('SHA release already exists; use the installed updater or inspect it manually')
    release.mkdir(mode=0o755)
    release.chmod(0o755)
    try:
        with tempfile.TemporaryFile() as archive:
            subprocess.run(['git', '-c', 'safe.directory=' + str(source), '-C', str(source), 'archive', '--format=tar', revision],
                           stdout=archive, check=True, cwd='/')
            archive.seek(0)
            with tarfile.open(fileobj=archive) as stream:
                for member in stream:
                    if (member.name.startswith('/') or '..' in Path(member.name).parts
                            or not (member.isfile() or member.isdir())):
                        raise RuntimeError('unsafe source archive')
                    target = release / member.name
                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        target.chmod(0o755)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        src = stream.extractfile(member)
                        if src is None:
                            raise RuntimeError('archive member has no file body')
                        with src, target.open('wb') as dest:
                            shutil.copyfileobj(src, dest)
                        target.chmod(0o755 if member.mode & 0o111 else 0o644)
        if prepare:
            command([sys.executable, '-I', '-m', 'venv', release / '.venv'])
            command([release / '.venv/bin/python', '-I', '-m', 'pip', '--isolated', 'install',
                     '--disable-pip-version-check', '--timeout', '15', '--retries', '1',
                     '-r', release / 'requirements.txt'])
        # pip/venv honor root's restrictive umask. Make code traversable by the
        # service user before health, never chmod system-Python symlink targets.
        for path in release.rglob('*'):
            if not path.is_symlink():
                path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)
        return release
    except BaseException:
        shutil.rmtree(release)
        raise

def atomic_file(path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.opikvm-install-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        sync_dir(path.parent)
    finally:
        if os.path.lexists(name):
            os.unlink(name)


def sync_dir(path):
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


RUNTIME_UNITS = ('opikvm-gadget', 'opikvm-network', 'opikvm-video', 'opikvm', 'opikvm-tailscale')
TLS_UNITS = ('opikvm-tls.service', 'opikvm-tls.timer')
ALL_UNITS = tuple(x + '.service' for x in RUNTIME_UNITS) + (
    'opikvm-update-recover.service', 'opikvm-update.service') + TLS_UNITS


def sudoers():
    # Dynamic argument globs are scoped to one validated helper operation, never
    # the whole helper. Debian 11 sudo predates argument-regex support.
    operations = ['restart ' + x for x in RUNTIME_UNITS]
    operations += ['reboot', 'hostname *', 'complete-state', 'provision',
                   'transaction-status *', 'transaction-latest', 'wifi-connect *',
                   'setup-mode', 'tailscale-key', 'tailscale-login', 'tailscale-login-url',
                   'tailscale-login-retry', 'setup-update-status', 'setup-update-check',
                   'setup-update-continue *', 'video *']
    return ''.join('opikvm ALL=(root) NOPASSWD: /usr/local/sbin/opikvm-helper ' + op + '\n'
                   for op in operations).encode()


def discovery_command(args):
    result = subprocess.run(args, check=True, capture_output=True, text=True, cwd='/', timeout=240,
                            env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/',
                                 'LANG': 'C.UTF-8', 'DEBIAN_FRONTEND': 'noninteractive'})
    return result.stdout.strip()


def ensure_local_discovery(run=None):
    """Explicit platform prerequisite, never called by the routine updater."""
    run = run or discovery_command
    try:
        installed = run(['/usr/bin/dpkg-query', '-W', '-f=${Status}', 'avahi-daemon'])
    except subprocess.CalledProcessError:
        installed = ''
    if installed.strip() != 'install ok installed':
        options = ['-o', 'Acquire::http::Timeout=15', '-o', 'Acquire::https::Timeout=15',
                   '-o', 'Acquire::Retries=0', '-o', 'DPkg::Lock::Timeout=30']
        run(['/usr/bin/apt-get', *options, 'update'])
        run(['/usr/bin/apt-get', *options, '--no-upgrade', 'install', '-y', 'avahi-daemon'])
    run(['/usr/bin/systemctl', 'enable', '--now', 'avahi-daemon.service'])


class PlatformInstall:
    def __init__(self, root=Path('/'), run=None, gid=None):
        self.root = Path(root)
        self.run = run or self.system_command
        self.gid = gid
        self.state = self.path('/var/lib/opikvm-update')
        self.journal = self.state / 'installer-transaction.json'
        self.live = self.path('/opt/orange-pi-kvm')
        self.credential_barrier = False

    def path(self, name):
        return self.root / name.lstrip('/')

    @staticmethod
    def system_command(args):
        # systemctl inspection uses nonzero for disabled/inactive/not-found.
        timeout = 30 if args[0] == 'systemctl' and args[-2:] == ['stop', 'opikvm.service'] else None
        result = subprocess.run([str(x) for x in args], text=True, capture_output=True, cwd='/', timeout=timeout)
        if result.returncode and not (args[0] == 'systemctl' and args[1] in ('is-enabled', 'is-active')):
            raise RuntimeError('installer command failed: ' + str(args[0]))
        return result.stdout.strip()

    def directory(self, name, mode=0o755, group=False):
        path = self.path(name)
        if path.is_symlink():
            raise RuntimeError('unsafe installer directory: ' + name)
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(mode)
        if self.root == Path('/'):
            os.chown(path, 0, self.gid if group and self.gid is not None else 0)
        return path

    def snapshot(self, path):
        if path.is_symlink():
            st = path.lstat()
            return {'link': os.readlink(path), 'uid': st.st_uid, 'gid': st.st_gid}
        if not path.exists():
            return None
        st = path.stat()
        if not path.is_file():
            raise RuntimeError('platform target is not a file: ' + str(path))
        return {'data': path.read_bytes().hex(), 'mode': st.st_mode & 0o777,
                'uid': st.st_uid, 'gid': st.st_gid}

    def restore(self, path, backup):
        if path.is_symlink() or path.is_file():
            path.unlink()
        if backup is not None:
            if 'link' in backup:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(backup['link'])
                if self.root == Path('/'):
                    os.lchown(path, backup['uid'], backup['gid'])
            else:
                atomic_file(path, bytes.fromhex(backup['data']), backup['mode'])
                if self.root == Path('/'):
                    os.chown(path, backup['uid'], backup['gid'])
        if path.parent.exists():
            sync_dir(path.parent)

    def network_lock(self):
        path = self.path('/run/opikvm-network.lock')
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
            if self.root == Path('/'):
                os.fchown(fd, 0, 0)
        finally:
            os.close(fd)

    def migrate_environment(self):
        alias = self.path('/etc/opikvm.env')
        runtime = self.path('/etc/opikvm/runtime.env')
        if runtime.is_symlink():
            raise RuntimeError('runtime environment must not be a symlink')
        if not runtime.exists():
            if alias.is_symlink():
                raise RuntimeError('runtime environment missing; refusing ambiguous legacy symlink')
            atomic_file(runtime, alias.read_bytes(), 0o640)
        runtime.chmod(0o640)
        if self.root == Path('/'):
            os.chown(runtime, 0, self.gid if self.gid is not None else 0)
        # Atomic rename rather than unlink + symlink; never expose missing env.
        pointer = alias.with_name('.opikvm.env.install')
        pointer.unlink(missing_ok=True)
        pointer.symlink_to('/etc/opikvm/runtime.env')
        os.replace(pointer, alias)
        sync_dir(alias.parent)

    def initialize_state(self, release):
        # Import only the reviewed release, never the caller's cwd/PYTHONPATH.
        # State is deliberately outside the platform journal: a password committed
        # during activation must remain authoritative after application rollback.
        self.run([release / '.venv/bin/python', '-I', '-c',
                  'import os, sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); '
                  'from opikvm.state import ApplianceStateStore, drain_credential_writers; '
                  'drain_credential_writers(sys.argv[5], expected_uid=int(sys.argv[3])) if sys.argv[6] == "1" else None; '
                  'ApplianceStateStore(sys.argv[2]).ensure(lock_timeout=10); '
                  'os.chown(sys.argv[2], int(sys.argv[3]), int(sys.argv[4])); '
                  'os.chmod(sys.argv[2], 0o640)',
                  release / 'src', self.path('/etc/opikvm/state.json'),
                  0 if self.root == Path('/') else os.getuid(),
                  self.gid if self.gid is not None else (0 if self.root == Path('/') else os.getgid()),
                  self.path('/usr/local/sbin/opikvm-helper'), '1' if self.credential_barrier else '0'])

    def resources(self, release):
        files = {
            '/usr/local/lib/opikvm-updater/updater.py': (release / 'src/opikvm/updater.py', 0o644),
            '/usr/local/sbin/opikvm-update': (release / 'scripts/opikvm-update', 0o755),
            '/usr/local/lib/opikvm-tls/tls_lifecycle.py': (release / 'src/opikvm/tls_lifecycle.py', 0o644),
            '/usr/local/sbin/opikvm-tls': (release / 'scripts/opikvm-tls', 0o755),
            '/usr/local/sbin/opikvm-helper': (release / 'scripts/opikvm-helper.sh', 0o750),
            '/etc/nginx/sites-available/opikvm': (release / 'systemd/opikvm-nginx.conf', 0o644),
        }
        for unit in ALL_UNITS:
            files['/etc/systemd/system/' + unit] = (release / 'systemd' / unit, 0o644)
        for unit in RUNTIME_UNITS:
            files['/etc/systemd/system/' + unit + '.service.d/10-update-recovery.conf'] = (
                release / 'systemd/opikvm-update-recovery.conf', 0o644)
        result = {name: (source.read_bytes(), mode) for name, (source, mode) in files.items()}
        result['/etc/sudoers.d/opikvm'] = (sudoers(), 0o440)
        result['/etc/udev/rules.d/80-opikvm-hid.rules'] = (
            b'KERNEL=="hidg[0-9]*", GROUP="opikvm", MODE="0660"\n', 0o644)
        result['/etc/tmpfiles.d/opikvm.conf'] = (b'f /run/opikvm-network.lock 0600 root root -\n', 0o644)
        config = self.path('/etc/opikvm-update.json')
        if not config.exists() and not config.is_symlink():
            result['/etc/opikvm-update.json'] = (
                b'{"repository":"https://github.com/deorditse/orange-pi-kvm.git"}\n', 0o644)
        return result

    def switch(self, target):
        self.live.parent.mkdir(parents=True, exist_ok=True)
        pointer = self.live.with_name('.orange-pi-kvm.install')
        pointer.unlink(missing_ok=True)
        pointer.symlink_to(target, target_is_directory=True)
        os.replace(pointer, self.live)
        sync_dir(self.live.parent)

    def persist(self, transaction):
        atomic_file(self.journal, (json.dumps(transaction, sort_keys=True) + '\n').encode(), 0o600)

    def retire_journal(self, transaction):
        # Completion is durable before deletion. A leftover terminal record must
        # never cause offline recovery to undo a completed activation/rollback.
        self.persist(dict(transaction, finalized=True))
        self.cleanup_journal()

    def cleanup_journal(self):
        self.journal.unlink(missing_ok=True)
        sync_dir(self.state)

    def rollback(self, transaction):
        # Stop a possibly accepted timer start before restoring/deleting its
        # unit file. Preserve an already-running pre-install timer.
        if (transaction['active'].get('opikvm-tls.timer') != 'active'
                and 'opikvm-tls.timer' in transaction['started']):
            self.run(['systemctl', '--job-mode=ignore-dependencies', 'stop', 'opikvm-tls.timer'])
        old = transaction['old']
        if old.get('legacy'):
            backup = Path(old['legacy'])
            if backup.exists():
                if self.live.is_symlink():
                    self.live.unlink()
                os.replace(backup, self.live)
                sync_dir(self.live.parent)
                sync_dir(backup.parent)
            elif not self.live.is_dir() or self.live.is_symlink():
                raise RuntimeError('legacy recovery backup is missing')
        elif old.get('link') is not None:
            self.switch(old['link'])
        elif self.live.is_symlink():
            self.live.unlink()
            sync_dir(self.live.parent)
        for name, backup in transaction['platform'].items():
            self.restore(self.path(name), backup)
        self.credential_barrier = False
        # Stop freshly started services that had no prior runtime before restoring
        # old web/video. Never restart, stop or rebind an existing network/HID.
        for unit in ('opikvm.service', 'opikvm-video.service', 'opikvm-tailscale.service', 'opikvm-network.service'):
            if transaction['active'].get(unit) != 'active' and unit in transaction['started']:
                self.run(['systemctl', '--job-mode=ignore-dependencies', 'stop', unit])
        self.run(['systemctl', 'daemon-reload'])
        # Enable links are filesystem resources too. Restore their exact prior
        # targets rather than invoking disable on units absent on first install.
        self.run(['nginx', '-t'])
        self.run(['systemctl', 'reload-or-restart', 'nginx.service'])
        for unit in ('opikvm-video.service', 'opikvm.service'):
            if transaction['active'].get(unit) == 'active':
                self.run(['systemctl', '--job-mode=ignore-dependencies', 'restart', unit])
        self.retire_journal(transaction)

    def recover(self):
        if self.journal.is_symlink():
            raise RuntimeError('unsafe installer journal')
        fd = os.open(str(self.state / 'update.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not self.journal.exists():
                return
            transaction = json.loads(self.journal.read_text())
            if transaction.get('finalized') is True:
                self.cleanup_journal()
            else:
                self.rollback(transaction)

    def activate(self, release, approved_tls_domain=None):
        if approved_tls_domain is not None:
            label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
            if (not isinstance(approved_tls_domain, str) or len(approved_tls_domain) > 253
                    or not re.fullmatch(r'(?:' + label + r'\.){2,}ts\.net', approved_tls_domain)):
                raise ValueError('explicit TLS approval requires an exact full own Tailscale domain')
        self.directory('/var/lib/opikvm-update', 0o750, group=True)
        lock_path = self.state / 'update.lock'
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('automatic update is busy; retry installation after it finishes') from None
            self._activate(Path(release), lock, approved_tls_domain)

    def _activate(self, release, lock, approved_tls_domain=None):
        if self.journal.exists():
            raise RuntimeError('unfinished installer transaction; run install_runtime.py recover first')
        if (self.state / 'transaction.json').exists():
            raise RuntimeError('recover the pending automatic update before installation')
        enabled = {unit: self.run(['systemctl', 'is-enabled', unit]).strip() for unit in ALL_UNITS}
        if enabled['opikvm-update.service'] in ('masked', 'masked-runtime'):
            raise RuntimeError('automatic updater is masked; explicit administrator unmask is required')
        active = {unit: self.run(['systemctl', 'is-active', unit]).strip() for unit in ALL_UNITS}
        resources = self.resources(release)
        if approved_tls_domain is not None:
            config = '/etc/opikvm/tailnet-tls/config.json'
            if self.path(config).is_symlink():
                raise RuntimeError('TLS consent configuration must not be a symlink')
            resources[config] = (json.dumps({'version': 1, 'domain': approved_tls_domain,
                                           'consent': True}).encode() + b'\n', 0o600)
        dispatcher = '/etc/NetworkManager/dispatcher.d/90-opikvm-update'
        targets = set(resources) | {dispatcher, '/etc/nginx/sites-enabled/default',
            '/etc/nginx/sites-enabled/opikvm', '/var/lib/opikvm-update/last-good.json',
            '/var/lib/opikvm-update/status.json', '/etc/opikvm.env', '/etc/opikvm/runtime.env',
            '/etc/opikvm-update.json'}
        for base in ('/etc/systemd/system', '/run/systemd/system'):
            targets.update(base + '/multi-user.target.wants/' + unit for unit in ALL_UNITS)
            targets.add(base + '/timers.target.wants/opikvm-tls.timer')
        old = {}
        if self.live.is_symlink():
            old['link'] = os.readlink(self.live)
        elif self.live.exists():
            if not self.live.is_dir():
                raise RuntimeError('live application path is not a directory')
            old['legacy'] = str(release.parent / ('legacy-' + str(time.time_ns())))
        transaction = {'old': old, 'platform': {name: self.snapshot(self.path(name)) for name in sorted(targets)},
                       'enabled': enabled, 'active': active, 'started': []}
        self.persist(transaction)
        terminal_publication_started = False
        try:
            # Keep the old helper inode alive for already-running bash readers,
            # but deny every new entry at the stable sudo-authorized path.
            helper = self.path('/usr/local/sbin/opikvm-helper')
            if helper.is_symlink():
                raise RuntimeError('credential helper must not be a symlink')
            atomic_file(helper, b'#!/bin/sh\nexit 75\n', 0o750)
            self.credential_barrier = True
            self.run(['systemctl', '--job-mode=ignore-dependencies', 'stop', 'opikvm.service'])
            # /etc takes precedence over /run: a runtime mask would NOT block
            # an already installed /etc unit. Keep the actual fragment masked
            # until finalization; the journal holds its exact previous bytes.
            update_unit = '/etc/systemd/system/opikvm-update.service'
            self.restore(self.path(update_unit), {'link': '/dev/null', 'uid': 0, 'gid': 0})
            self.run(['systemctl', 'daemon-reload'])
            self.run(['systemctl', 'stop', 'opikvm-update.service'])
            if (self.state / 'transaction.json').exists():
                raise RuntimeError('automatic update interrupted; recover it before installation')
            for name in ('/usr/local/lib/opikvm-updater', '/usr/local/lib/opikvm-tls', '/usr/local/sbin', '/etc/sudoers.d',
                         '/etc/udev/rules.d', '/etc/tmpfiles.d', '/etc/NetworkManager/dispatcher.d'):
                self.directory(name)
            self.directory('/etc/opikvm', 0o750, group=True)
            # Namespace allowlisted parents must exist before systemd starts
            # even when no issuance consent has been configured yet.
            for name in ('/etc/opikvm/tailnet-tls', '/etc/opikvm/tailnet-tls/enabled',
                         '/var/lib/opikvm-tls'):
                self.directory(name)
            self.migrate_environment()
            self.directory('/etc/opikvm/transactions', 0o700)
            for name in ('provisioning.lock', 'bootstrap.lock'):
                provision_lock = self.path('/etc/opikvm/' + name)
                if not provision_lock.exists():
                    atomic_file(provision_lock, b'', 0o600)
            for name, (data, mode) in resources.items():
                if name not in (update_unit, '/usr/local/sbin/opikvm-helper'):
                    atomic_file(self.path(name), data, mode)
            updater_config = self.path('/etc/opikvm-update.json')
            if updater_config.is_symlink():
                raise RuntimeError('updater config must not be a symlink')
            updater_config.chmod(0o644)
            if self.root == Path('/'):
                os.chown(updater_config, 0, 0)
            self.run(['visudo', '-cf', '/etc/sudoers.d/opikvm'])
            self.restore(self.path('/etc/nginx/sites-enabled/default'), None)
            self.restore(self.path('/etc/nginx/sites-enabled/opikvm'), {'link': '/etc/nginx/sites-available/opikvm', 'uid': 0, 'gid': 0})
            self.run(['nginx', '-t'])
            self.network_lock()
            self.run(['systemd-tmpfiles', '--create', '/etc/tmpfiles.d/opikvm.conf'])
            self.run(['udevadm', 'control', '--reload-rules'])
            self.run(['systemctl', 'daemon-reload'])
            # Start, never restart: restarting this Requires dependency could
            # propagate to existing network/HID units. Pending journals were
            # rejected before activation, so an already-active recovery is clean.
            fcntl.flock(lock, fcntl.LOCK_UN)
            self.run(['systemctl', 'start', 'opikvm-update-recover.service'])
            if old.get('legacy'):
                os.replace(self.live, old['legacy'])
                sync_dir(self.live.parent)
                sync_dir(release.parent)
            self.initialize_state(release)
            self.switch(release)
            data, mode = resources['/usr/local/sbin/opikvm-helper']
            atomic_file(helper, data, mode)
            self.credential_barrier = False
            if not old:
                # Fresh install only. A bound gadget must never run the rebinding
                # setup script just because its service has not been started yet.
                udc = self.path('/sys/kernel/config/usb_gadget/opikvm/UDC')
                bound = udc.exists() and bool(udc.read_text().strip())
                if not bound:
                    self.run(['systemctl', '--job-mode=ignore-dependencies', 'start', 'opikvm-gadget.service'])
                for unit in ('opikvm-network.service', 'opikvm-tailscale.service'):
                    transaction['started'].append(unit)
                    self.persist(transaction)
                    self.run(['systemctl', '--job-mode=ignore-dependencies', 'start', unit])
            for unit in ('opikvm-video.service', 'opikvm.service'):
                transaction['started'].append(unit)
                self.persist(transaction)
                self.run(['systemctl', '--job-mode=ignore-dependencies', 'restart', unit])
            # Existing HID devices retain their binding but need the current ACL.
            for name in ('/dev/hidg0', '/dev/hidg1'):
                node = self.path(name)
                if node.exists() and self.gid is not None:
                    os.chown(node, 0, self.gid)
                    node.chmod(0o660)
            self.run(['systemctl', 'reload-or-restart', 'nginx.service'])
            self.run(['/usr/local/sbin/opikvm-update', '--finalize-bootstrap'])
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Network dispatcher and boot checks are armed only after health.
            atomic_file(self.path(dispatcher), (release / 'scripts/90-opikvm-update').read_bytes(), 0o755)
            data, mode = resources[update_unit]
            atomic_file(self.path(update_unit), data, mode)
            self.run(['systemctl', 'daemon-reload'])
            self.run(['systemctl', 'enable', *(unit for unit in ALL_UNITS if unit != 'opikvm-tls.service')])
            # Start only the timer. Its worker acquires update.lock separately;
            # synchronously starting that worker here would deadlock this TTY.
            transaction['started'].append('opikvm-tls.timer')
            self.persist(transaction)
            self.run(['systemctl', 'start', 'opikvm-tls.timer'])
            # persist() can fail after os.replace but before directory fsync.
            # From this boundary onward only offline recovery may interpret the
            # observed pending/finalized record; do not begin another rollback.
            terminal_publication_started = True
            self.retire_journal(transaction)
        except BaseException as error:
            if terminal_publication_started:
                raise RuntimeError('installer finalization uncertain; inspect health and run explicit recovery') from error
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.rollback(transaction)
            except BaseException as exc:
                raise RuntimeError('installer rollback incomplete; journal retained for console recovery') from exc
            raise

def main(argv=None):
    import argparse
    import grp
    parser = argparse.ArgumentParser(description='Explicit root installer support')
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('revision', 'stage', 'activate'):
        action_parser = sub.add_parser(action)
        action_parser.add_argument('path', type=Path)
        if action == 'activate':
            action_parser.add_argument('--approved-tls-domain', default=None,
                                       help='exact own domain explicitly approved for public certificate issuance')
    sub.add_parser('recover')
    sub.add_parser('discovery')
    args = parser.parse_args(argv)
    try:
        if args.action == 'revision':
            print(source_revision(args.path))
            return 0
        if os.geteuid() != 0:
            raise RuntimeError('installer operation requires local root authorization')
        if args.action == 'stage':
            print(stage_release(args.path, Path('/opt/opikvm-releases')))
        elif args.action == 'discovery':
            source_revision(Path(__file__).resolve().parents[1])
            ensure_local_discovery()
            print('Local discovery prerequisite ready')
        else:
            installer = PlatformInstall(gid=grp.getgrnam('opikvm').gr_gid)
            if args.action == 'activate':
                release = args.path.resolve(strict=True)
                if release.parent != Path('/opt/opikvm-releases') or not re.fullmatch('[0-9a-f]{40}', release.name):
                    raise RuntimeError('installer activation requires the final SHA-addressed release')
                installer.activate(release, approved_tls_domain=args.approved_tls_domain)
            else:
                installer.recover()
        return 0
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
        # Neither Git/pip output nor configuration contents should leak credentials.
        print('Installer step failed. Verify clean committed source, SHA path, health and root recovery journal.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
