"""Native disposable-root TLS installer fixtures. No privileged commands run."""
import json
import os
import fcntl
import socket
import subprocess
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_install_runtime import load_helper, ROOT

DOMAIN = 'orangepizero2w.taila06ad9.ts.net'
CONFIG = '/etc/opikvm/tailnet-tls/config.json'


class TLSInstallationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.helper = load_helper()
        self.release = self.root / ('releases/' + 'a' * 40)
        files = ['src/opikvm/updater.py', 'src/opikvm/tls_lifecycle.py',
                 'scripts/opikvm-update', 'scripts/opikvm-tls',
                 'scripts/opikvm-helper.sh', 'scripts/90-opikvm-update',
                 'systemd/opikvm-update-recovery.conf', 'systemd/opikvm-nginx.conf']
        files += ['systemd/' + x for x in self.helper.ALL_UNITS]
        files += ['systemd/opikvm-tls.service', 'systemd/opikvm-tls.timer']
        for name in files:
            path = self.release / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture ' + name)
        self.path('/etc/opikvm.env').parent.mkdir(parents=True)
        self.path('/etc/opikvm.env').write_bytes(b'disposable fixture only\n')
        self.calls = []
        self.callback = lambda args: None
        self.installer = self.helper.PlatformInstall(self.root, run=self.run_command)

    def path(self, name):
        return self.root / name.lstrip('/')

    def run_command(self, args):
        args = [str(x) for x in args]
        self.calls.append(args)
        self.callback(args)
        return 'disabled' if 'is-enabled' in args else 'inactive' if 'is-active' in args else ''

    def test_explicit_activation_pins_consent_but_absent_option_never_infers_it(self):
        self.installer.activate(self.release)
        self.assertFalse(self.path(CONFIG).exists())
        resources = self.installer.resources(self.release)
        for target in ['/usr/local/lib/opikvm-tls/tls_lifecycle.py', '/usr/local/sbin/opikvm-tls',
                       '/etc/systemd/system/opikvm-tls.service', '/etc/systemd/system/opikvm-tls.timer']:
            self.assertIn(target, resources)
        self.installer.activate(self.release, approved_tls_domain=DOMAIN)
        self.assertEqual(json.loads(self.path(CONFIG).read_text()),
                         {'version': 1, 'domain': DOMAIN, 'consent': True})
        self.assertEqual(self.path(CONFIG).stat().st_mode & 0o777, 0o600)
        self.installer.activate(self.release)
        self.assertEqual(json.loads(self.path(CONFIG).read_text())['domain'], DOMAIN)
        before = len(self.calls)
        for domain in ['other.ts.net', DOMAIN + '.', '', True]:
            with self.assertRaises((ValueError, RuntimeError)):
                self.installer.activate(self.release, approved_tls_domain=domain)
        self.assertEqual(len(self.calls), before)

    def test_only_timer_is_armed_after_health_without_releasing_update_lock(self):
        def observe(args):
            if ('enable' in args or 'start' in args) and 'opikvm-tls.timer' in args:
                self.assertIn(['/usr/local/sbin/opikvm-update', '--finalize-bootstrap'], self.calls)
                with self.path('/var/lib/opikvm-update/update.lock').open('a') as lock:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.callback = observe
        self.installer.activate(self.release, approved_tls_domain=DOMAIN)
        self.assertIn(['systemctl', 'start', 'opikvm-tls.timer'], self.calls)
        self.assertFalse(any('opikvm-tls.service' in args and
                             any(op in args for op in ('enable', 'start', 'restart'))
                             for args in self.calls))
        self.assertEqual(self.path('/usr/local/sbin/opikvm-tls').stat().st_mode & 0o777, 0o755)

    def test_failed_timer_start_restores_links_consent_and_preserves_coherent_pair(self):
        config = self.path(CONFIG)
        config.parent.mkdir(parents=True)
        original = b'{"version":1,"domain":"prior.tailnet.ts.net","consent":true}\n'
        config.write_bytes(original)
        config.chmod(0o600)
        pair = config.parent / 'versions/retained'
        pair.mkdir(parents=True)
        (pair / 'key.pem').write_bytes(b'disposable test-only retained pair')
        link = self.path('/etc/systemd/system/timers.target.wants/opikvm-tls.timer')
        captured = {}
        def fail_timer(args):
            if 'enable' in args and 'opikvm-tls.timer' in args:
                captured.update(json.loads(self.installer.journal.read_text()))
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to('/etc/systemd/system/opikvm-tls.timer')
            if args == ['systemctl', 'start', 'opikvm-tls.timer']:
                raise RuntimeError('timer activation failed')
        self.callback = fail_timer
        with self.assertRaisesRegex(RuntimeError, 'timer activation failed'):
            self.installer.activate(self.release, approved_tls_domain=DOMAIN)
        self.assertIn('/etc/systemd/system/timers.target.wants/opikvm-tls.timer', captured['platform'])
        self.assertIn('/run/systemd/system/timers.target.wants/opikvm-tls.timer', captured['platform'])
        self.assertFalse(link.is_symlink())
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual((pair / 'key.pem').read_bytes(), b'disposable test-only retained pair')
        self.assertIn(['systemctl', '--job-mode=ignore-dependencies', 'stop', 'opikvm-tls.timer'], self.calls)
        self.assertFalse(self.installer.journal.exists())

    def test_nginx_optional_include_supports_empty_certificate_state(self):
        text = (ROOT / 'systemd/opikvm-nginx.conf').read_text()
        glob = '/etc/opikvm/tailnet-tls/enabled/*.conf'
        self.assertIn('include ' + glob + ';', text)
        self.assertEqual(text.count('ssl_certificate /etc/opikvm/tls.crt;'), 1)
        self.assertEqual(text.count('ssl_certificate_key /etc/opikvm/tls.key;'), 1)
        self.assertIn('allow 192.168.4.0/24;', text)
        self.assertEqual(text.count('proxy_set_header X-Real-IP $remote_addr;'), 2)
        self.assertEqual(text.count('proxy_set_header X-Forwarded-Proto $scheme;'), 2)
        enabled = self.root / 'empty-enabled'
        enabled.mkdir()
        certificate, key = self.root / 'fixture.pem', self.root / 'fixture.key'
        subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(key), '-out', str(certificate), '-days', '1',
                        '-subj', '/CN=disposable.invalid'], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ports = []
        for _ in range(2):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                ports.append(sock.getsockname()[1])
        text = text.replace('listen 80 default_server;', 'listen 127.0.0.1:%s default_server;' % ports[0])
        text = text.replace('listen 443 ssl;', 'listen 127.0.0.1:%s ssl;' % ports[1])
        text = text.replace('listen [::]:80 default_server;', '').replace('listen [::]:443 ssl;', '')
        text = text.replace('/etc/opikvm/tls.crt', str(certificate)).replace('/etc/opikvm/tls.key', str(key))
        text = text.replace(glob, str(enabled / '*.conf'))
        config = self.root / 'nginx.conf'
        config.write_text('pid %s;\nerror_log %s;\nevents {}\nhttp { access_log off;\n%s\n}\n' %
                          (self.root / 'nginx.pid', self.root / 'nginx.log', text))
        result = subprocess.run(['/usr/sbin/nginx', '-t', '-c', str(config), '-p', str(self.root)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_root_activation_cli_forwards_only_explicit_certificate_consent(self):
        release = Path('/opt/opikvm-releases/' + 'a' * 40)
        with patch.object(self.helper.os, 'geteuid', return_value=0), \
                patch('grp.getgrnam', return_value=SimpleNamespace(gr_gid=123)), \
                patch.object(Path, 'resolve', return_value=release), \
                patch.object(self.helper, 'PlatformInstall') as install:
            try:
                code = self.helper.main(['activate', str(release), '--approved-tls-domain', DOMAIN])
            except SystemExit as error:
                self.fail('root activation CLI lacks explicit TLS consent option: ' + str(error))
            self.assertEqual(code, 0)
            install.return_value.activate.assert_called_once_with(release, approved_tls_domain=DOMAIN)
            install.reset_mock()
            self.assertEqual(self.helper.main(['activate', str(release)]), 0)
            install.return_value.activate.assert_called_once_with(release, approved_tls_domain=None)

    def test_namespace_and_public_status_parents_exist_without_inferring_consent(self):
        previous = os.umask(0o077)
        try:
            self.installer.activate(self.release)
        finally:
            os.umask(previous)
        for name in ('/etc/opikvm/tailnet-tls', '/etc/opikvm/tailnet-tls/enabled',
                     '/var/lib/opikvm-tls', '/usr/local/lib/opikvm-tls'):
            with self.subTest(path=name):
                self.assertTrue(self.path(name).is_dir())
                self.assertEqual(self.path(name).stat().st_mode & 0o777, 0o755)
        self.assertFalse(self.path(CONFIG).exists())


if __name__ == '__main__':
    unittest.main()
