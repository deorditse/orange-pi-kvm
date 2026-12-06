import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from opikvm import state_cli
from opikvm import __main__ as entrypoint


class PrivilegedBoundaryTests(unittest.TestCase):
    def test_require_configured_fails_closed_without_consuming_stdin(self):
        import tempfile
        from opikvm.state import ApplianceStateStore
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            store.ensure()
            with patch.object(state_cli, 'Settings', return_value=Mock(state_path=store.path)), \
                 patch.object(sys, 'argv', ['state_cli', 'require-configured']), \
                 patch('os.geteuid', return_value=0), patch.object(sys, 'stdin', io.StringIO('not-json')):
                with self.assertRaises(SystemExit):
                    state_cli.main()
                store.complete_onboarding('admin', 'test-normal-password', 'kvm-one')
                state_cli.main()

    def test_legacy_state_cli_delegates_to_proof_checked_provisioner(self):
        payload = {'username': 'admin', 'password': 'test-normal-password', 'hostname': 'kvm-one'}
        import json
        with patch.object(sys, 'argv', ['state_cli']), patch.object(sys, 'stdin', io.StringIO(json.dumps(payload))), \
             patch('os.geteuid', return_value=0), patch('opikvm.state_cli.Provisioner', create=True) as provisioner, \
             patch.object(state_cli.grp, 'getgrnam', return_value=Mock(gr_gid=123)), \
             patch('os.chown'), patch('os.chmod'):
            provisioner.return_value.submit.side_effect = RuntimeError('proof checked')
            with self.assertRaisesRegex(RuntimeError, 'proof checked'):
                state_cli.main()
            provisioner.return_value.submit.assert_called_once_with(payload)

    def test_helper_operations_have_root_side_password_replacement_gate(self):
        text = (ROOT / 'scripts/opikvm-helper.sh').read_text()
        gate = text.split('case "$command" in')[1]
        self.assertIn('require-configured', gate)
        for operation in ['restart', 'reboot', 'hostname', 'transaction-status', 'transaction-latest',
                          'wifi-connect', 'setup-mode', 'tailscale-key', 'tailscale-login', 'tailscale-login-url', 'video']:
            self.assertIn(operation, gate.split('esac')[0])

    def test_server_preserves_actual_socket_peer_for_auth_boundary(self):
        with patch.object(entrypoint.uvicorn, 'run') as run:
            entrypoint.main()
        self.assertIs(run.call_args.kwargs.get('proxy_headers'), False)

    def test_nginx_overwrites_identity_and_tls_forwarding_headers(self):
        text = (ROOT / 'systemd/opikvm-nginx.conf').read_text()
        self.assertEqual(text.count('proxy_set_header X-Real-IP $remote_addr;'), 2)
        self.assertEqual(text.count('proxy_set_header X-Forwarded-Proto $scheme;'), 2)

    def test_helper_serializes_network_and_retires_tailscale_radio_dance(self):
        text = (ROOT / 'scripts/opikvm-helper.sh').read_text()
        self.assertIn('cd /', text.split('case "$command"')[0])
        self.assertIn('flock -x', text)
        self.assertIn('/run/opikvm-network.lock', text)
        self.assertIn('provision)', text)
        self.assertIn('transaction-status)', text)
        section = text.split('  tailscale-interactive)')[1].split('    ;;')[0]
        self.assertNotIn('nmcli', section)
        self.assertNotIn('mktemp /run/', text)
        self.assertNotIn('getent ahosts login.tailscale.com', text)

    def test_video_settings_replace_in_writable_root_directory_not_etc_mount(self):
        text = (ROOT / 'scripts/opikvm-helper.sh').read_text()
        self.assertIn('ENV_FILE=/etc/opikvm/runtime.env', text)
        self.assertIn('mktemp /etc/opikvm/.runtime.env.', text)
        unit = (ROOT / 'systemd/opikvm.service').read_text()
        paths = next(line for line in unit.splitlines() if line.startswith('ReadWritePaths='))
        self.assertNotIn('/etc/opikvm.env', paths.split('=', 1)[1].split())

    def test_bootstrap_issue_requires_root_and_console_without_logging_token(self):
        output = io.StringIO()
        output.isatty = lambda: False
        with patch.object(sys, 'argv', ['state_cli', 'bootstrap']), patch.object(sys, 'stdout', output), patch('os.geteuid', return_value=0):
            with self.assertRaises(SystemExit):
                state_cli.main()
        self.assertNotIn('tskey', output.getvalue())
        output.isatty = lambda: True
        with patch.object(sys, 'argv', ['state_cli', 'bootstrap']), patch.object(sys, 'stdout', output), patch('os.geteuid', return_value=1000):
            with self.assertRaises(SystemExit):
                state_cli.main()


if __name__ == '__main__':
    unittest.main()
