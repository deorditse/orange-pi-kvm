"""Root-controlled, stdlib-only staged updater; also installed as a standalone file.

Repository main is trusted root code. Never import this runner from a user checkout
when invoking it as root: install a root-owned copy under /usr/local/lib.
"""
from __future__ import annotations

from dataclasses import dataclass
import configparser
import json
import fcntl
import hashlib
import http.client
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import tarfile
import tempfile
import threading
import time
import uuid
from urllib.parse import urlsplit


class Rejected(RuntimeError):
    pass


class Offline(RuntimeError):
    pass


@dataclass
class Config:
    repository: str = "https://github.com/deorditse/orange-pi-kvm.git"
    checkout: Path = Path("/var/lib/opikvm-update/repo")
    releases: Path = Path("/opt/opikvm-releases")
    current: Path = Path("/opt/orange-pi-kvm")
    state_dir: Path = Path("/var/lib/opikvm-update")
    platform_dir: Path = Path("/etc/systemd/system")
    expected_uid: int = 0
    command_timeout: int = 45
    health_timeout: int = 30
    status_gid: int = -1
    appliance_state: Path = Path('/etc/opikvm/state.json')
    credential_helper: Path = Path('/usr/local/sbin/opikvm-helper')


class Updater:
    HEALTH_URL = "http://127.0.0.1:8000/healthz"
    PLATFORM = ("opikvm.service", "opikvm-video.service")

    def __init__(self, config):
        self.config = config
        self.status = {}

    def command(self, args, timeout=None):
        env = dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", LANG="C.UTF-8", HOME="/",
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0",
                   PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        # Do not log stdout/stderr: remote URLs and tooling can echo secrets.
        process = subprocess.Popen([str(x) for x in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True, env=env, cwd="/")
        try:
            stdout, _ = process.communicate(timeout=timeout or self.config.command_timeout)
        except BaseException:
            # Kill Git HTTPS helpers / pip build workers too, including manual CLI
            # invocations outside systemd's service cgroup.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise
        if process.returncode:
            raise RuntimeError("command failed: " + Path(str(args[0])).name)
        return stdout.decode().strip()

    def git(self, *args, transport_options=None):
        return self.command(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                             "-c", "http.sslVerify=true", "-c", "http.followRedirects=false", "-c", "protocol.allow=never",
                             "-c", "protocol.https.allow=always", *(transport_options or []), *args])

    def atomic_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".update-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(value, stream, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fchmod(stream.fileno(), 0o640 if path.name == "status.json" else 0o600)
                if path.name == "status.json" and self.config.status_gid != -1:
                    os.fchown(stream.fileno(), -1, self.config.status_gid)
                os.fsync(stream.fileno())
            os.replace(name, path)
            self.sync_dir(path.parent)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    @staticmethod
    def sync_dir(path):
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def report(self, result, **fields):
        if self.status.get('job_id'):
            self.status['phase'] = 'rolled_back' if result == 'recovered' else result
            if result in self.SETUP_ACTIVE:
                self.status['acknowledged'] = False
        self.status.update(fields, last_check=result, updated_at=int(time.time()))
        self.atomic_json(self.config.state_dir / "status.json", self.status)
        return result

    SETUP_ACTIVE = ('queued', 'checking', 'preparing', 'activating', 'recovering')
    SETUP_FAILURE = ('offline', 'rejected', 'failed', 'rolled_back')

    def setup_epoch(self):
        """Observe active Wi-Fi activation identity, not browser-supplied flags."""
        try:
            boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            network = self.command(['nmcli', '-t', '-f', 'GENERAL.TYPE,GENERAL.CON-PATH',
                                    'device', 'show'], timeout=3)
            blocks = network.split('\n\n')
            wifi = '\n'.join(block for block in blocks if 'GENERAL.TYPE:wifi' in block)
            if not boot or not wifi or '/ActiveConnection/' not in wifi:
                return None
            return hashlib.sha256((boot + '\n' + wifi).encode()).hexdigest()
        except Exception:
            return None

    def setup_installed(self):
        try:
            release = self.config.current.resolve(strict=True)
            good = json.loads((self.config.state_dir / 'last-good.json').read_text())
            if (self.config.current.is_symlink() and release.parent == self.config.releases.resolve()
                    and release.is_dir() and re.fullmatch(r'[0-9a-f]{40}', release.name)
                    and good.get('sha') == release.name):
                return release.name
        except (OSError, ValueError):
            pass
        return None

    def setup_pending(self):
        return any((self.config.state_dir / name).exists()
                   for name in ('transaction.json', 'installer-transaction.json'))

    def setup_service_active(self):
        try:
            output = self.command(['systemctl', 'show', '--property=ActiveState', '--property=Job',
                                   'opikvm-update.service'], timeout=3)
            fields = dict(line.split('=', 1) for line in output.splitlines() if '=' in line)
            if not {'ActiveState', 'Job'}.issubset(fields):
                return None
            if fields.get('ActiveState') in {'active', 'activating', 'reloading', 'deactivating'}:
                return True
            job = fields.get('Job', '').split(' ', 1)[0]
            if job and job != '0':
                return True
            return False if fields.get('ActiveState') in {'inactive', 'failed'} else None
        except Exception:
            return None  # Unknown service state cannot authorize continuation.

    def setup_view(self, reconcile=False, service_idle=False):
        record = self.status
        installed = self.setup_installed()
        epoch = self.setup_epoch()
        pending = self.setup_pending()
        job = record.get('job_id')
        if not isinstance(job, str) or not re.fullmatch(r'[0-9a-f]{32}', job):
            job = None
        phase = record.get('phase', 'idle') if job else 'idle'
        if phase not in self.SETUP_ACTIVE + self.SETUP_FAILURE + ('idle', 'unchanged', 'updated', 'rollback_failed'):
            phase = 'idle'
        if reconcile and phase in self.SETUP_ACTIVE and not pending:
            updated = record.get('updated_at')
            if (isinstance(updated, (int, float)) and not isinstance(updated, bool)
                    and time.time() - updated > 5 and service_idle):
                phase = 'failed'
        valid = bool(job and epoch and record.get('setup_epoch') == epoch and installed
                     and record.get('installed_sha') == installed and not pending)
        if not valid and phase not in self.SETUP_ACTIVE and phase != 'rollback_failed':
            phase = 'idle'
        acknowledged = bool(valid and service_idle and record.get('acknowledged') is True and phase in self.SETUP_FAILURE)
        available = record.get('available_sha')
        if not isinstance(available, str) or not re.fullmatch(r'[0-9a-f]{40}', available):
            available = None
        return dict(job_id=job, phase=phase, installed_sha=installed, available_sha=available,
                    resolved=bool(valid and service_idle and (phase in ('unchanged', 'updated') or acknowledged)),
                    can_continue=bool(valid and service_idle and phase in self.SETUP_FAILURE),
                    acknowledged=acknowledged,
                    error='Update did not complete successfully' if phase in self.SETUP_FAILURE + ('rollback_failed',) else None)

    def enqueue_setup(self):
        self.command(['systemctl', 'start', '--no-block', 'opikvm-update.service'], timeout=5)

    def setup_status(self):
        return self.setup_action('status')

    def setup_check(self):
        return self.setup_action('check')

    def setup_continue(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r'[0-9a-f]{32}', job_id):
            raise Rejected('invalid setup job identity')
        return self.setup_action('continue', job_id)

    def setup_action(self, action, job_id=None):
        c = self.config
        c.state_dir.mkdir(parents=True, exist_ok=True)
        self.owned(c.state_dir)
        path = c.state_dir / 'update.lock'
        if path.is_symlink():
            raise Rejected('unsafe lock path')
        queued_job = None
        with path.open('a') as lock:
            acquired = False
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError:
                pass
            status = c.state_dir / 'status.json'
            self.status = json.loads(status.read_text()) if status.exists() else {}
            service_idle = acquired and self.setup_service_active() is False
            view = self.setup_view(reconcile=acquired, service_idle=service_idle)
            if not acquired:
                if action == 'continue':
                    raise Rejected('update operation is active')
                view.update(resolved=False, can_continue=False, acknowledged=False)
                return view
            result = view
            if action == 'continue':
                if not view['can_continue'] or view['job_id'] != job_id:
                    raise Rejected('update continuation is not available for this operation')
                self.status.update(phase=view['phase'], acknowledged=True)
                self.report(view['phase'])
                result = self.setup_view(reconcile=True, service_idle=service_idle)
            if action == 'check' and view['phase'] not in self.SETUP_ACTIVE and not self.setup_pending():
                if not service_idle:
                    raise Rejected('Unable to confirm updater is inactive with no pending job')
                self.status = dict(job_id=uuid.uuid4().hex, phase='queued', setup_epoch=self.setup_epoch(),
                                   installed_sha=self.setup_installed(), available_sha=None, acknowledged=False)
                self.report('queued')
                queued_job = self.status['job_id']
                result = self.setup_view(reconcile=True, service_idle=service_idle)
        # A newly started worker takes this same nonblocking flock. Start only
        # after releasing it, otherwise the worker can exit busy before work starts.
        if queued_job:
            try:
                self.enqueue_setup()
            except Exception:
                # A lost systemctl reply does not mean systemd rejected the job.
                # Keep its identity queued; observational reconciliation requires
                # both the start grace and a confirmed inactive/no-job service.
                return self.setup_status()
            return self.setup_status()
        return result

    def switch(self, release):
        pointer = self.config.current.with_name(self.config.current.name + ".update")
        pointer.unlink(missing_ok=True)
        pointer.symlink_to(release, target_is_directory=True)
        os.replace(pointer, self.config.current)
        self.sync_dir(self.config.current.parent)

    def check_policy(self, release):
        try:
            policy = json.loads((release / "scripts/update-policy.json").read_text())
        except (OSError, ValueError) as exc:
            raise Rejected("missing update policy; explicit installer upgrade required") from exc
        if policy != {"schema": 1, "state_schema": 1}:
            raise Rejected("unsupported state/update schema; explicit installer upgrade required")

    def freeze(self, release):
        # Never chmod venv symlink targets (the system Python is outside the release).
        for path in release.rglob("*"):
            if not path.is_symlink():
                path.chmod(0o555 if path.is_dir() or path.stat().st_mode & 0o111 else 0o444)
        release.chmod(0o555)
        # Durability must precede writing the activation journal/current pointer.
        for path in release.rglob("*"):
            if path.is_file() and not path.is_symlink():
                with path.open("rb") as stream:
                    os.fsync(stream.fileno())
        for path in sorted((p for p in release.rglob("*") if p.is_dir() and not p.is_symlink()),
                           key=lambda p: len(p.parts), reverse=True):
            self.sync_dir(path)
        self.sync_dir(release)
        self.sync_dir(release.parent)

    def remove_release(self, release):
        if release.is_symlink():
            raise Rejected("unsafe release directory")
        for path in release.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(path.stat().st_mode | 0o700)
        release.chmod(0o700)
        shutil.rmtree(release)

    def prune(self, current, previous):
        for path in self.config.releases.iterdir():
            if re.fullmatch(r"[0-9a-f]{40}", path.name) and path.name not in (current, previous) and path.is_dir():
                self.remove_release(path)

    def finalize_bootstrap(self):
        c = self.config
        if (c.state_dir / "transaction.json").exists():
            raise Rejected("recover pending transaction before bootstrap")
        release = c.current.resolve(strict=True)
        if not c.current.is_symlink() or release.parent != c.releases.resolve() or not re.fullmatch(r"[0-9a-f]{40}", release.name):
            raise Rejected("bootstrap requires SHA-addressed current symlink")
        self.owned(release, recursive=True, venv_links=True)
        self.check_policy(release)
        self.health()
        self.freeze(release)
        self.atomic_json(c.state_dir / "last-good.json", {"sha": release.name, "previous": None})
        return self.report("bootstrapped", installed_sha=release.name, available_sha=None, error=None, rollback_error=None)

    def validate_source(self, release):
        if not (release / "src/opikvm/app.py").is_file():
            raise RuntimeError("incompatible release: missing application")
        for path in (release / "src").rglob("*.py"):
            compile(path.read_bytes(), str(path), "exec")

    def prepare(self, release):
        self.validate_source(release)
        self.command(["/usr/bin/python3", "-I", "-m", "venv", release / ".venv"], timeout=120)
        requirements = release / "requirements.txt"
        if not requirements.is_file():
            raise RuntimeError("incompatible release: missing requirements")
        self.command([release / ".venv/bin/python", "-I", "-m", "pip", "--isolated", "install",
                      "--disable-pip-version-check", "--timeout", "15", "--retries", "1",
                      "-r", requirements], timeout=300)

    def validate_platform(self, release):
        self.command(["systemd-analyze", "verify", *[release / "systemd" / n for n in self.PLATFORM]])

    def restart(self, units):
        if units:
            # Existing Wants=network/gadget must not reactivate intentionally stopped
            # recovery networking or rebind HID as a side effect of a web restart.
            self.command(["systemctl", "--job-mode=ignore-dependencies", "restart", *units])

    def health(self):
        deadline = time.monotonic() + self.config.health_timeout
        endpoint = urlsplit(self.HEALTH_URL)
        while time.monotonic() < deadline:
            connection = None
            timer = None
            try:
                for unit in self.PLATFORM:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("health deadline exceeded")
                    self.command(["systemctl", "is-active", "--quiet", unit], timeout=min(3, remaining))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("health deadline exceeded")
                # Connect only to loopback, without proxies or redirects. Bound
                # connect first, then interrupt the captured socket at the absolute
                # deadline across request, status line, headers and body framing.
                connection = http.client.HTTPConnection("127.0.0.1", endpoint.port or 80,
                                                        timeout=min(2, remaining))
                connection.connect()
                transport = connection.sock
                def expire():
                    try:
                        transport.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                timer = threading.Timer(max(0, deadline - time.monotonic()), expire)
                timer.daemon = True
                timer.start()
                connection.request("GET", endpoint.path or "/")
                with connection.getresponse() as response:
                    body = json.loads(response.read(4096))
                    if time.monotonic() < deadline and response.status == 200 and body.get("status") == "ok":
                        return
            except Exception:
                pass
            finally:
                if timer is not None:
                    timer.cancel()
                    timer.join()
                if connection is not None:
                    connection.close()
            time.sleep(min(0.5, max(0, deadline - time.monotonic())))
        raise RuntimeError("application/component health deadline exceeded")

    def owned(self, path, recursive=False, venv_links=False):
        paths = [path]
        if recursive:
            paths.extend(path.rglob("*"))
        if self.config.expected_uid == 0:
            paths.extend(path.parents)
        for item in paths:
            st = item.lstat()
            if item.is_symlink() and venv_links and path / ".venv" in item.parents:
                if st.st_uid not in (0, self.config.expected_uid):
                    raise Rejected("unsafe venv link owner")
                self.owned(item.resolve(strict=True))
                continue
            if item.is_symlink() or st.st_uid not in (0, self.config.expected_uid) or st.st_mode & 0o022:
                raise Rejected("unsafe owner, permissions or symlink: " + item.name)

    def verify_checkout(self):
        c = self.config
        self.owned(c.checkout, recursive=True)
        # Inspect as data before any Git command can invoke configured helpers.
        parser = configparser.RawConfigParser()
        allowed = {"core": {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase", "precomposeunicode"},
                   'remote "origin"': {"url", "fetch", "tagopt"}, 'branch "main"': {"remote", "merge"}}
        try:
            parser.read_string((c.checkout / ".git/config").read_text())
            if parser.defaults() or any(section not in allowed or not set(parser[section]).issubset(allowed[section])
                                        for section in parser.sections()):
                raise Rejected("unsupported Git transport/configuration override")
        except configparser.Error as exc:
            raise Rejected("ambiguous Git configuration") from exc
        for hook in (c.checkout / ".git/hooks").glob("*"):
            if not hook.name.endswith(".sample"):
                raise Rejected("foreign Git hooks are not supported")
        origin = self.git("-C", str(c.checkout), "config", "--get-all", "remote.origin.url")
        if origin != c.repository:
            raise Rejected("origin does not match root-controlled repository")
        if self.git("-C", str(c.checkout), "status", "--porcelain", "--untracked-files=all"):
            raise Rejected("source checkout has local modifications")

    def verify_candidate(self, installed, candidate):
        c = self.config
        if not re.fullmatch(r"[0-9a-f]{40}", candidate):
            raise Rejected("invalid candidate identity")
        try:
            self.git("-C", str(c.checkout), "merge-base", "--is-ancestor", installed, candidate)
            head = self.git("-C", str(c.checkout), "rev-parse", "HEAD")
            self.git("-C", str(c.checkout), "merge-base", "--is-ancestor", head, candidate)
        except RuntimeError as exc:
            raise Rejected("main diverged or rewound; manual reconciliation required") from exc
        tree = self.git("-C", str(c.checkout), "ls-tree", "-r", candidate)
        if any(line.startswith(("160000", "120000")) or line.split("\t")[-1] == ".gitmodules"
               for line in tree.splitlines()):
            raise Rejected("submodules and source symlinks are unsupported")

    def daemon_reload(self):
        self.command(["systemctl", "daemon-reload"])

    def write_platform(self, name, data, mode=0o644):
        if name not in self.PLATFORM:
            raise Rejected("journal contains unsupported platform resource")
        target = self.config.platform_dir / name
        if target.is_symlink():
            raise Rejected("platform target must not be a symlink")
        if data is None:
            target.unlink(missing_ok=True)
        else:
            fd, temp = tempfile.mkstemp(prefix=".opikvm-", dir=str(target.parent))
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(bytes.fromhex(data))
                    os.fchmod(stream.fileno(), mode)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, target)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
        self.sync_dir(target.parent)

    def clear_transaction(self):
        (self.config.state_dir / "transaction.json").unlink(missing_ok=True)
        self.sync_dir(self.config.state_dir)

    def recover(self, startup=False):
        c = self.config
        journal = c.state_dir / "transaction.json"
        if not journal.exists():
            return "clean"
        transaction = json.loads(journal.read_text())
        good_path = c.state_dir / "last-good.json"
        good = json.loads(good_path.read_text()) if good_path.exists() else {}
        if good.get("sha") == transaction["candidate"]:
            self.clear_transaction()
            return self.report("updated", installed_sha=transaction["candidate"])
        old = transaction["previous"]
        if not re.fullmatch(r"[0-9a-f]{40}", old) or not (c.releases / old).is_dir():
            raise Rejected("last healthy release missing; manual recovery required")
        self.switch(c.releases / old)
        for name, backup in transaction["platform"].items():
            self.write_platform(name, backup["data"], backup["mode"])
        if transaction["platform"]:
            self.daemon_reload()
        if 'credential_helper' in transaction:
            self.restore_credential_helper(transaction['credential_helper'])
            self.credential_barrier = False
        # Recovery depends only on durable releases/platform journal, never Git
        # availability, mutable checkout metadata, app venv or network access.
        # Boot recovery precedes normal services; never start them recursively.
        if not startup:
            units = transaction['units']
            if transaction.get('web_active') is False:
                self.stop_web()
                units = [unit for unit in units if unit != 'opikvm.service']
            self.restart(units)
            if transaction.get('web_active') is not False:
                self.health()
        self.clear_transaction()
        return self.report("recovered", installed_sha=old, failed_sha=transaction["candidate"], rollback_error=None)

    def web_state(self):
        return self.command(['systemctl', 'show', '--property=ActiveState', '--value', 'opikvm.service'])

    def stop_web(self):
        self.command(['systemctl', '--job-mode=ignore-dependencies', 'stop', 'opikvm.service'])

    def snapshot_credential_helper(self):
        helper = self.config.credential_helper
        if helper.is_symlink():
            raise Rejected('credential helper must not be a symlink')
        if not helper.exists():
            return None
        self.owned(helper)
        st = helper.stat()
        return dict(data=helper.read_bytes().hex(), mode=st.st_mode & 0o777,
                    uid=st.st_uid, gid=st.st_gid)

    def restore_credential_helper(self, backup):
        helper = self.config.credential_helper
        if helper.is_symlink():
            raise Rejected('credential helper must not be a symlink')
        helper.parent.mkdir(parents=True, exist_ok=True)
        if backup is None:
            helper.unlink(missing_ok=True)
            self.sync_dir(helper.parent)
            return
        fd, name = tempfile.mkstemp(prefix='.credential-helper-', dir=str(helper.parent))
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(bytes.fromhex(backup['data']))
                os.fchown(stream.fileno(), backup['uid'], backup['gid'])
                os.fchmod(stream.fileno(), backup['mode'])
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, helper)
            self.sync_dir(helper.parent)
        finally:
            if os.path.lexists(name):
                os.unlink(name)

    def initialize_state(self, release):
        # Migration belongs to the candidate's privileged, isolated interpreter,
        # not web startup. Credentials are never part of a rollback snapshot.
        self.command([release / '.venv/bin/python', '-I', '-c',
                      'import os, sys; sys.dont_write_bytecode = True; sys.path.insert(0, sys.argv[1]); '
                      'from opikvm.state import ApplianceStateStore, drain_credential_writers; '
                      'drain_credential_writers(sys.argv[5], expected_uid=int(sys.argv[3])) if sys.argv[6] == "1" else None; '
                      'ApplianceStateStore(sys.argv[2]).ensure(lock_timeout=10); '
                      'os.chown(sys.argv[2], int(sys.argv[3]), int(sys.argv[4])); '
                      'os.chmod(sys.argv[2], 0o640)',
                      release / 'src', self.config.appliance_state,
                      self.config.expected_uid, self.config.status_gid,
                      self.config.credential_helper, '1' if getattr(self, 'credential_barrier', False) else '0'])

    def activate(self, release, old, units, platform):
        c = self.config
        backup = {}
        for name in platform:
            target = c.platform_dir / name
            if target.is_symlink():
                raise Rejected("platform target must not be a symlink")
            backup[name] = {"data": target.read_bytes().hex() if target.exists() else None,
                            "mode": target.stat().st_mode & 0o777 if target.exists() else 0o644}
        helper_backup = self.snapshot_credential_helper()
        web_active = self.web_state() == 'active'
        units = list(dict.fromkeys([*units, 'opikvm.service']))
        self.atomic_json(c.state_dir / "transaction.json", {"candidate": release.name, "previous": old.name,
                         "units": units, "platform": backup, 'credential_helper': helper_backup,
                         'web_active': web_active})
        self.report("activating")
        try:
            self.restore_credential_helper(dict(data=b'#!/bin/sh\nexit 75\n'.hex(), mode=0o750,
                                               uid=c.expected_uid, gid=os.getgid()))
            self.credential_barrier = True
            self.stop_web()
            for name in platform:
                self.write_platform(name, (release / "systemd" / name).read_bytes().hex())
            if platform:
                self.daemon_reload()
            self.initialize_state(release)
            self.switch(release)
            self.restore_credential_helper(helper_backup)
            self.credential_barrier = False
            self.restart(units)
            self.health()
            self.git("-C", str(c.checkout), "checkout", "--detach", release.name)
            self.atomic_json(c.state_dir / "last-good.json", {"sha": release.name, "previous": old.name})
        except Exception:
            try:
                self.recover()
                return self.report("rolled_back", error="candidate activation failed", failed_sha=release.name)
            except Exception:
                # Preserve journal for startup retry, do not claim successful rollback.
                return self.report("rollback_failed", error="candidate activation failed", failed_sha=release.name,
                                   rollback_error="restore/restart/health failed; journal retained for recovery")
        self.clear_transaction()
        self.prune(release.name, old.name)
        return self.report("updated", installed_sha=release.name)

    def run(self, action="update"):
        c = self.config
        c.state_dir.mkdir(parents=True, exist_ok=True)
        self.owned(c.state_dir)
        lock_path = c.state_dir / "update.lock"
        if lock_path.is_symlink():
            raise Rejected("unsafe lock path")
        worker_path = c.state_dir / "worker.lock"
        if worker_path.is_symlink():
            raise Rejected("unsafe worker lock path")
        with worker_path.open("a") as worker, lock_path.open("a") as lock:
            try:
                fcntl.flock(worker.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "busy"
            # Observers hold update.lock only during bounded observations. A
            # scheduled worker must wait for them instead of discarding its job.
            # The separate worker lock keeps real duplicate triggers immediate.
            deadline = time.monotonic() + 30
            while True:
                try:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        return "busy"
                    time.sleep(0.05)
            status = c.state_dir / "status.json"
            if status.exists():
                self.status = json.loads(status.read_text())
            if action == "recover":
                try:
                    return self.recover(startup=True)
                except Exception:
                    return self.report("rollback_failed", rollback_error="startup restore failed; recovery journal retained")
            if action == "finalize-bootstrap":
                return self.finalize_bootstrap()
            if self.status.get('phase') != 'queued' and not (c.state_dir / 'transaction.json').exists():
                self.status = dict(job_id=uuid.uuid4().hex, setup_epoch=self.setup_epoch(),
                                   installed_sha=self.setup_installed(), acknowledged=False)
                self.report('checking', available_sha=None)
            return self.checked_run()

    def checked_run(self):
        try:
            return self._run()
        except Rejected as exc:
            return self.report("rejected", error=str(exc))
        except Offline:
            return self.report("offline", error="remote unavailable; retry on next infrastructure connection")
        except Exception:
            return self.report("failed", error="preparation failed; inspect root updater journal and compatibility")

    def _run(self):
        c = self.config
        c.state_dir.mkdir(parents=True, exist_ok=True)
        c.releases.mkdir(parents=True, exist_ok=True)
        status = c.state_dir / "status.json"
        if status.exists():
            self.status = json.loads(status.read_text())
        if self.recover() != "clean":
            return "recovered"
        old = c.current.resolve(strict=True)
        installed = old.name
        good_path = c.state_dir / "last-good.json"
        if not good_path.exists() or json.loads(good_path.read_text()).get("sha") != installed:
            raise Rejected("initial healthy release not finalized; run installed --finalize-bootstrap")
        self.owned(c.releases)
        self.owned(old)
        self.report("checking", installed_sha=installed, available_sha=self.status.get("available_sha"), error=None, rollback_error=None)
        url = urlsplit(c.repository)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise Rejected("repository must be a credential-free HTTPS URL")
        if not c.current.is_symlink() or old.parent != c.releases.resolve() or not re.fullmatch(r"[0-9a-f]{40}", installed):
            raise Rejected("installer must bootstrap an immutable SHA release and current symlink")
        if not c.checkout.exists():
            try:
                self.git("clone", "--no-checkout", "--no-tags", "--no-recurse-submodules", "--single-branch", "--branch", "main", "--", c.repository, str(c.checkout))
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                if c.checkout.exists():
                    shutil.rmtree(c.checkout)
                raise Offline() from exc
            self.git("-C", str(c.checkout), "checkout", "--detach", installed)
        self.verify_checkout()
        try:
            self.git("-C", str(c.checkout), "fetch", "--no-tags", "--no-recurse-submodules", "origin",
                     "+refs/heads/main:refs/remotes/origin/main")
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            raise Offline() from exc
        candidate = self.git("-C", str(c.checkout), "rev-parse", "refs/remotes/origin/main^{commit}")
        self.verify_candidate(installed, candidate)
        self.report("preparing", available_sha=candidate)
        if candidate == installed:
            return self.report("unchanged")
        changed = self.git("-C", str(c.checkout), "diff", "--name-only", installed, candidate).splitlines()
        allowed_platform = {"systemd/" + name for name in self.PLATFORM}
        allowed_scripts = {"scripts/update-policy.json", "scripts/diagnose.sh", "scripts/find_capture.sh"}
        if any((p.startswith("systemd/") and p not in allowed_platform) or
               (p.startswith("scripts/") and p not in allowed_scripts) for p in changed):
            raise Rejected("platform change outside routine allowlist; run explicit installer upgrade")
        release = c.releases / candidate
        if release.exists():
            # Never reuse partially prepared or previously failed candidate trees.
            self.remove_release(release)
        release.mkdir()
        archive = c.state_dir / "candidate.tar"
        self.git("-C", str(c.checkout), "archive", "--format=tar", "--output=" + str(archive), candidate)
        try:
            with tarfile.open(archive) as stream:
                for member in stream:
                    dest = release / member.name
                    if member.name.startswith("/") or ".." in Path(member.name).parts or not (member.isfile() or member.isdir()):
                        raise Rejected("unsafe release archive")
                    if member.isdir():
                        dest.mkdir(parents=True, exist_ok=True)
                    else:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with stream.extractfile(member) as source, dest.open("wb") as target:
                            shutil.copyfileobj(source, target)
                        dest.chmod(0o755 if member.mode & 0o111 else 0o644)
        finally:
            archive.unlink(missing_ok=True)
        self.check_policy(release)
        self.prepare(release)
        self.validate_platform(release)
        self.freeze(release)
        changed = self.git("-C", str(c.checkout), "diff", "--name-only", installed, candidate).splitlines()
        units = []
        if any(p.startswith(("src/", "web/")) or p == "requirements.txt" for p in changed):
            units.append("opikvm.service")
        if any(p.startswith(("src/opikvm/video", "src/opikvm/config", "src/opikvm/hardware", "src/opikvm/__init__")) or p == "requirements.txt" for p in changed):
            units.append("opikvm-video.service")
        platform = [name for name in self.PLATFORM if "systemd/" + name in changed]
        for name in platform:
            if name not in units:
                units.append(name)
        return self.activate(release, old, units, platform)


def load_config(path=Path("/etc/opikvm-update.json"), expected_uid=0, status_gid=-1):
    config = Config(expected_uid=expected_uid, status_gid=status_gid)
    updater = Updater(config)
    updater.owned(path)
    if path.stat().st_size > 16384:
        raise ValueError("updater config too large")
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict) or set(raw) != {"repository"} or not isinstance(raw["repository"], str):
        raise ValueError("updater configuration must contain only repository")
    config.repository = raw["repository"]
    return config


def main(argv=None):
    import argparse
    import grp
    import sys
    parser = argparse.ArgumentParser(description="Root-owned staged main updater")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--recover", action="store_true", help="restore interrupted update before normal service startup")
    group.add_argument("--finalize-bootstrap", action="store_true", help="health-check and commit installer's initial SHA release")
    group.add_argument('--setup-status', action='store_true', help='read public initial-update operation state')
    group.add_argument('--setup-check', action='store_true', help='enqueue one fixed initial-update operation')
    group.add_argument('--setup-continue', metavar='JOB_ID', help='acknowledge a completed healthy fallback')
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        print("updater requires root", file=sys.stderr)
        return 1
    try:
        config = load_config(status_gid=grp.getgrnam("opikvm").gr_gid)
        if args.setup_status or args.setup_check or args.setup_continue is not None:
            updater = Updater(config)
            if args.setup_status:
                result = updater.setup_status()
            elif args.setup_check:
                result = updater.setup_check()
            else:
                result = updater.setup_continue(args.setup_continue)
            print(json.dumps(result, sort_keys=True))
            return 0
        action = "recover" if args.recover else "finalize-bootstrap" if args.finalize_bootstrap else "update"
        result = Updater(config).run(action)
        print("opikvm update: " + result)
        if result == "busy":
            return 75 if action != "update" else 0
        return 0 if result in ("updated", "unchanged", "offline", "recovered", "clean", "bootstrapped") else 1
    except Exception:
        # Never echo third-party tooling or credential-bearing configuration.
        print("updater failed; verify root-owned config, permissions and recovery journal", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
