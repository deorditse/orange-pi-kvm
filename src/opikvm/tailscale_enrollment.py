"""Root-only serialized enrollment; no imports from the mutable checkout."""
from pathlib import Path
import argparse
import fcntl
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit


def authorization_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(ord(c) < 33 for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == 'https' and parsed.hostname == 'login.tailscale.com'
                and not parsed.username and not parsed.password and not parsed.port
                and parsed.path.startswith('/') and parsed.path != '/'):
            return value
    except ValueError:
        pass
    return None


class Enrollment:
    def __init__(self, directory=Path('/etc/opikvm'), lock=Path('/etc/opikvm/tailscale-login.lock'),
                 expected_uid=0, status_gid=-1):
        self.directory = directory
        self.lock = lock
        self.expected_uid = expected_uid
        self.status_gid = status_gid
        self.metadata = directory / 'tailscale-login-status.json'

    def owned(self, path):
        data = path.lstat()
        if stat.S_ISLNK(data.st_mode) or data.st_uid != self.expected_uid or data.st_mode & 0o022:
            raise RuntimeError('Unsafe enrollment path')

    def command(self, args, timeout=3):
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   cwd='/', start_new_session=True,
                                   env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/', 'LANG': 'C.UTF-8'})
        try:
            output, _ = process.communicate(timeout=timeout)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise
        if process.returncode:
            raise RuntimeError('Enrollment command failed')
        return output.decode()

    def status(self):
        value = json.loads(self.command(['/usr/bin/tailscale', 'status', '--json']))
        if not isinstance(value, dict):
            raise RuntimeError('Status unavailable')
        return value

    def record(self, phase):
        fd, name = tempfile.mkstemp(prefix='.ts-login-', dir=str(self.directory))
        try:
            with os.fdopen(fd, 'w') as stream:
                json.dump({'phase': phase}, stream)
                stream.flush()
                os.fchmod(stream.fileno(), 0o640)
                if self.status_gid != -1:
                    os.fchown(stream.fileno(), -1, self.status_gid)
                os.fsync(stream.fileno())
            os.replace(name, self.metadata)
            parent = os.open(str(self.directory), os.O_RDONLY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def previous(self):
        try:
            with self.metadata.open() as stream:
                value = json.loads(stream.read(4096))
            return value.get('phase') if isinstance(value, dict) else None
        except (OSError, ValueError):
            return None

    def current_url(self):
        observed = self.status()
        if observed.get('BackendState') != 'NeedsLogin':
            raise RuntimeError('Authorization is not required or not ready')
        url = authorization_url(observed.get('AuthURL'))
        if not url:
            raise RuntimeError('Authorization URL unavailable')
        return url

    def login(self, retry=False):
        self.owned(self.directory)
        self.owned(self.lock.parent)
        if self.lock.exists() or self.lock.is_symlink():
            self.owned(self.lock)
        with self.lock.open('a') as lock:
            os.fchmod(lock.fileno(), 0o600)
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Authorization request already active') from None
            observed = self.status()
            if observed.get('BackendState') not in {'NeedsLogin', 'Stopped'}:
                raise RuntimeError('Authorization is not required or not ready')
            url = authorization_url(observed.get('AuthURL'))
            if url:
                return url  # Never regenerate a still-pending attempt, including retry races.
            if self.previous() in {'starting', 'pending', 'failed'} and not retry:
                raise RuntimeError('Explicit authorization retry required')
            self.record('starting')
            try:
                # No flags: preserve all existing daemon preferences and identity.
                try:
                    self.command(['/usr/bin/tailscale', 'up'], timeout=8)
                except (RuntimeError, subprocess.SubprocessError):
                    pass  # The daemon may already have published a URL before CLI timeout.
                observed = self.status()
                if observed.get('BackendState') == 'Running':
                    self.record('running')
                    raise RuntimeError('Device is already authorized')
                url = authorization_url(observed.get('AuthURL'))
                if not url:
                    raise RuntimeError('Authorization URL unavailable')
                self.record('pending')
                return url
            except Exception:
                if self.previous() != 'running':
                    self.record('failed')
                raise


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['login', 'retry', 'url'])
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        return 1
    try:
        import grp
        enrollment = Enrollment(status_gid=grp.getgrnam('opikvm').gr_gid)
        result = enrollment.current_url() if args.action == 'url' else enrollment.login(retry=args.action == 'retry')
        print(result)
        return 0
    except Exception:
        print('Authorization unavailable; refresh device status', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
