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
