"""Root-side provisioning. Secrets enter on stdin, never command arguments."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import time
import subprocess
import sys
import re
import ipaddress
from pathlib import Path
from dataclasses import replace

from .state import ApplianceStateStore, StateError, HOSTNAME_RE


def atomic_json(path: Path, data: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
    temp = path.with_name('.' + path.name + '.' + secrets.token_hex(8))
    try:
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temp.unlink(missing_ok=True)


@contextlib.contextmanager
def exclusive(path: Path, *, blocking: bool = True, timeout: float | None = None):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
    with open(path, 'a', encoding='utf-8') as stream:
        os.chmod(path, 0o600)
        if timeout is None:
            fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        else:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Network lock deadline exceeded') from None
                    time.sleep(min(.05, max(0, deadline - time.monotonic())))
        yield


class BootstrapStore:
    """One 256-bit capability; five attempts per persistent 60-second window."""

    def __init__(self, path: Path, clock=time.time):
        self.path = Path(path)
        self.clock = clock

    def issue(self) -> str:
        token = secrets.token_urlsafe(32)
        with exclusive(self.path.with_suffix('.lock')):
            atomic_json(self.path, {'digest': hashlib.sha256(token.encode()).hexdigest(),
                                    'expires_at': self.clock() + 600, 'attempts': 0, 'window': self.clock()})
        return token

    def consume(self, token: str) -> None:
        with exclusive(self.path.with_suffix('.lock')):
            try:
                data = json.loads(self.path.read_text())
            except (OSError, ValueError):
                raise StateError('Bootstrap token is invalid or expired') from None
            now = self.clock()
            if now - data['window'] >= 60:
                data.update(window=now, attempts=0)
            if data['attempts'] >= 5:
                raise StateError('Too many bootstrap attempts; retry later')
            data['attempts'] += 1
            valid = now < data['expires_at'] and hmac.compare_digest(
                data['digest'], hashlib.sha256(token.encode()).hexdigest())
            if valid:
                data['digest'] = ''
                data['expires_at'] = 0
            atomic_json(self.path, data)
            if not valid:
                raise StateError('Bootstrap token is invalid or expired')


class Provisioner:
    def __init__(self, store: ApplianceStateStore, *, runner=subprocess.run,
                 network_lock=Path('/run/opikvm-network.lock'), interface='wlan0',
                 setup_profile='opikvm-setup', gid=None):
        self.store = store
        self.directory = store.path.parent / 'transactions'
        self.runner = runner
        self.network_lock = Path(network_lock)
        self.interface = interface
        self.setup_profile = setup_profile
        self.gid = gid

    def _run(self, args, *, stdin=None, timeout=20):
        try:
            return self.runner(args, input=stdin, text=True, capture_output=True,
                               check=True, timeout=timeout).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            raise StateError('System action failed') from None

    def _readable(self, path):
        if self.gid is not None:
            os.chown(path, 0, self.gid)
            os.chmod(path, 0o750 if path.is_dir() else 0o640)

    def _result(self, transaction, data):
        atomic_json(self.directory / (transaction + '.json'), data, 0o640)
        self._readable(self.directory)
        self._readable(self.directory / (transaction + '.json'))

    @staticmethod
    def _id(transaction):
        if not re.fullmatch('[a-f0-9]{32}', transaction):
            raise StateError('Transaction ID is invalid')
        return transaction

    def status(self, transaction):
        path = self.directory / (self._id(transaction) + '.json')
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            raise StateError('Transaction not found') from None
        if data['state'] in {'pending', 'running'} and time.time() - data['created_at'] > 120:
            data.update(state='failed', error='Network change interrupted; reconnect using saved panel credentials')
            self._result(transaction, data)
            (self.directory / (transaction + '.request')).unlink(missing_ok=True)
        return data

    def latest(self):
        results = [self.status(path.stem) for path in self.directory.glob('*.json')]
        if not results:
            return {'state': 'idle'}
        return max(results, key=lambda result: result['created_at'])

    def submit(self, payload):
        with exclusive(self.store.path.parent / 'provisioning.lock'):
            if any(self.status(path.stem)['state'] in {'pending', 'running'}
                   for path in self.directory.glob('*.json')):
                raise StateError('A network change is already active')
            previous = self.store.load()
            first_login = payload.get('first_login') is True
            recovery = 'bootstrap_token' in payload
            if previous.password_change_required and not (first_login or recovery):
                raise StateError('Password replacement is required')
            if first_login:
                if (not previous.password_change_required or recovery or
                        any(key in payload for key in ('ssid', 'wifi_password', 'hidden')) or
                        payload.get('hostname', previous.hostname) != previous.hostname):
                    raise StateError('Only first password replacement is allowed')
                if not self.store.authenticate(payload.get('current_username', ''), payload.get('current_password', '')):
                    raise StateError('Current credentials are required')
                if 'username' not in payload or 'password' not in payload:
                    raise StateError('Replacement credentials are required')
            prepared = previous
            if 'username' in payload:
                prepared = self.store.prepare_onboarding(payload['username'], payload['password'], payload['hostname'])
            elif 'hostname' in payload:
                if not HOSTNAME_RE.fullmatch(payload['hostname']):
                    raise StateError('Hostname is invalid')
                prepared = replace(previous, hostname=payload['hostname'].lower())
            ssid = payload.get('ssid')
            password = payload.get('wifi_password', '')
            if ssid is not None and (not ssid or len(ssid.encode()) > 32 or '\n' in ssid or
                                     '\n' in password or (password and not 8 <= len(password) <= 63)):
                raise StateError('Wi-Fi credentials are invalid')
            if 'bootstrap_token' in payload:
                if previous.onboarding_complete or not prepared.onboarding_complete:
                    raise StateError('Bootstrap is only available before onboarding')
                BootstrapStore(self.store.path.parent / 'bootstrap.json').consume(payload['bootstrap_token'])
            elif previous.onboarding_complete and prepared != previous:
                if not self.store.authenticate(payload.get('current_username', ''), payload.get('current_password', '')):
                    raise StateError('Current credentials are required')
            if prepared != previous:
                if prepared.hostname != previous.hostname:
                    self._run(['hostnamectl', 'set-hostname', prepared.hostname])
                self.store.save(prepared)
                self._readable(self.store.path)
            if ssid is None:
                return {'ok': True, 'reauthenticate': prepared != previous}
            transaction = secrets.token_hex(16)
            result = {'id': transaction, 'state': 'pending', 'created_at': time.time(),
                      'addresses': ['https://' + prepared.hostname + '.local/'],
                      'reauthenticate': prepared != previous}
            self._result(transaction, result)
            atomic_json(self.directory / (transaction + '.request'),
                        {'ssid': ssid, 'wifi_password': password, 'hidden': bool(payload.get('hidden'))})
            try:
                self._run(['systemd-run', '--quiet', '--collect', '--unit=opikvm-network-' + transaction,
                           '--on-active=2s', '--property=RuntimeMaxSec=110',
                           '--setenv=KVM_STATE_PATH=' + str(self.store.path),
                           '--setenv=KVM_WIFI_INTERFACE=' + self.interface,
                           '--setenv=KVM_SETUP_PROFILE=' + self.setup_profile,
                           '--setenv=PYTHONPATH=' + str(Path(__file__).resolve().parents[1]),
                           sys.executable, '-m', 'opikvm.provisioning', 'worker', transaction])
            except StateError:
                result.update(state='failed', error='Could not schedule network change')
                self._result(transaction, result)
                (self.directory / (transaction + '.request')).unlink(missing_ok=True)
                raise
            return result

    def worker(self, transaction):
        transaction = self._id(transaction)
        request = self.directory / (transaction + '.request')
        result = self.status(transaction)
        try:
            with exclusive(self.network_lock, timeout=10):
                if not self.interface:
                    devices = self._run(['nmcli', '-t', '-f', 'DEVICE,TYPE', 'device', 'status'], timeout=5)
                    self.interface = next((line.rsplit(':', 1)[0] for line in devices.splitlines()
                                           if line.endswith(':wifi')), '')
                    if not self.interface:
                        raise StateError('No Wi-Fi interface found')
                payload = json.loads(request.read_text())
                if (not isinstance(payload, dict) or
                        not isinstance(payload.get('ssid'), str) or
                        not isinstance(payload.get('wifi_password'), str) or
                        not isinstance(payload.get('hidden'), bool)):
                    raise StateError('Network change request is invalid')
                result['state'] = 'running'
                self._result(transaction, result)
                previous = self._run(['nmcli', '-g', 'GENERAL.CON-UUID', 'device', 'show', self.interface], timeout=5)
                try:
                    old_addresses = self._addresses()
                except (StateError, ValueError):
                    old_addresses = []
                try:
                    args = ['nmcli', '--wait', '20', '--ask', 'device', 'wifi', 'connect', payload['ssid'],
                            'ifname', self.interface, 'name', 'opikvm-client-' + transaction]
                    if payload['hidden']:
                        args += ['hidden', 'yes']
                    self._run(args, stdin=payload['wifi_password'] + '\n', timeout=25)
                    addresses = self._addresses()
                    if not addresses or 'http://192.168.4.1/' in addresses:
                        raise StateError('Wi-Fi has no usable LAN address')
                    result.update(state='succeeded', addresses=addresses)
                except (StateError, ValueError):
                    result.update(state='failed', error='Wi-Fi connection failed; previous credentials remain valid',
                                  addresses=['http://192.168.4.1/'])
                    try:
                        if not previous or previous == '--':
                            raise StateError('No previous connection')
                        self._run(['nmcli', '--wait', '15', 'connection', 'up', 'uuid', previous], timeout=20)
                        if old_addresses:
                            result['addresses'] = old_addresses
                    except StateError:
                        self._run(['nmcli', '--wait', '10', 'connection', 'up', self.setup_profile], timeout=15)
                self._result(transaction, result)
        except (OSError, StateError, ValueError):
            result.update(state='failed', error='Network change interrupted or another network action is active')
            self._result(transaction, result)
        finally:
            request.unlink(missing_ok=True)

    def _addresses(self):
        output = self._run(['nmcli', '-g', 'IP4.ADDRESS', 'device', 'show', self.interface], timeout=5)
        addresses = []
        for line in output.splitlines():
            ip = ipaddress.ip_interface(line).ip
            if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast):
                scheme = 'http' if str(ip) == '192.168.4.1' else 'https'
                addresses.append(scheme + '://' + str(ip) + '/')
        return addresses


def main():
    import grp
    from .config import Settings
    if os.geteuid() != 0:
        raise SystemExit('Local root authorization required')
    config = Settings()
    service = Provisioner(ApplianceStateStore(config.state_path), interface=config.wifi_interface,
                          setup_profile=config.setup_profile, gid=grp.getgrnam('opikvm').gr_gid)
    try:
        if sys.argv[1] == 'worker':
            service.worker(sys.argv[2])
        elif sys.argv[1] == 'submit':
            print(json.dumps(service.submit(json.load(sys.stdin))))
        elif sys.argv[1] == 'status':
            print(json.dumps(service.status(sys.argv[2])))
        elif sys.argv[1] == 'latest':
            print(json.dumps(service.latest()))
        elif sys.argv[1] == 'wifi-connect':
            print(json.dumps(service.submit({'ssid': sys.argv[2], 'hidden': sys.argv[3] == 'yes',
                                             'wifi_password': sys.stdin.readline().rstrip('\n')})))
        else:
            raise StateError('Unsupported provisioning action')
    except (StateError, ValueError, KeyError):
        raise SystemExit('Provisioning action failed') from None


if __name__ == '__main__':
    main()
