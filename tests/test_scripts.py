import sys
import configparser
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class PlatformFilesTests(unittest.TestCase):
    def test_installer_leaves_credential_initialization_to_transactional_activation(self):
        text = (ROOT / 'scripts/install.sh').read_text()
        self.assertNotIn('ApplianceStateStore', text)
        self.assertNotIn('.ensure()', text)
        self.assertIn('activate "$INSTALL_DIR"', text)

    def test_installer_reports_new_first_login_and_mandatory_password_change(self):
        text = (ROOT / 'scripts/install.sh').read_text()
        self.assertIn('admin / 12345678', text)
        self.assertIn('Change the password immediately after login', text)
        self.assertNotIn('123 / 123', text)

    def test_web_sudo_boundary_does_not_implicitly_enable_no_new_privileges(self):
        unit = configparser.ConfigParser(interpolation=None)
        unit.read(ROOT/'systemd/opikvm.service')
        service = unit['Service']
        self.assertEqual(service['User'], 'opikvm')
        self.assertEqual(service['ProtectSystem'], 'strict')
        self.assertEqual(service['ProtectHome'], 'true')
        self.assertEqual(service['ProtectControlGroups'], 'true')
        boolean_guards = ['NoNewPrivileges','PrivateDevices','ProtectKernelTunables',
                          'ProtectKernelModules','ProtectKernelLogs','ProtectClock',
                          'MemoryDenyWriteExecute','RestrictRealtime','RestrictSUIDSGID',
                          'DynamicUser','LockPersonality']
        for key in boolean_guards:
            self.assertIn(service.get(key, 'false').lower(), ['false','no','0'], key+' prevents the intended sudo helper transition on systemd 247')
        for key in ['SystemCallFilter','SystemCallArchitectures','RestrictAddressFamilies','RestrictNamespaces']:
            self.assertFalse(service.get(key, '').strip(), key+' implicitly enables NoNewPrivileges')

    def test_install_has_setup_contract_and_no_reverse_tunnel(self):
        text = (ROOT / "scripts/install.sh").read_text()
        for value in ("OrangePi-KVM-Setup", "12345678", "192.168.4.1", "tailscale.com/install.sh"):
            self.assertIn(value, text)
        self.assertNotIn("autossh", text)
        self.assertIn('chown -R root:root "$INSTALL_DIR"', text)
        self.assertIn("No USB Device Controller found", text)
        self.assertNotIn("KVM_PASSWORD_B64", text)
        self.assertIn("openssl req -x509", text)
        self.assertIn("TAILSCALE_DEB", text)
        self.assertIn("--max-time", text)
        self.assertFalse((ROOT / "systemd/opikvm-tunnel.service").exists())

    def test_helper_has_fixed_allowlist(self):
        text = (ROOT / "scripts/opikvm-helper.sh").read_text()
        self.assertIn("opikvm-video", text)
        self.assertIn("Service is not allowed", text)
        self.assertNotIn("eval ", text)
        self.assertIn('--auth-key="file:$keyfile"', text)
        self.assertNotIn('--auth-key="$key"', text)

    def test_separate_units_and_unprivileged_web(self):
        for name in ("opikvm-gadget", "opikvm-network", "opikvm-video", "opikvm", "opikvm-tailscale"):
            self.assertTrue((ROOT / f"systemd/{name}.service").exists())
        web = (ROOT / "systemd/opikvm.service").read_text()
        self.assertIn("User=opikvm", web)
        self.assertNotIn("User=root", web)
        nginx = (ROOT / "systemd/opikvm-nginx.conf").read_text()
        self.assertIn("listen 80", nginx)
        self.assertIn("allow 192.168.4.0/24", nginx)
        self.assertIn("listen 443 ssl", nginx)
        self.assertIn("127.0.0.1:8000", nginx)

    def test_installer_preserves_live_release_and_configuration(self):
        text = (ROOT / 'scripts/install.sh').read_text()
        self.assertNotIn('rm -rf "$INSTALL_DIR"', text)
        self.assertIn('if [[ ! -e "$ENV_FILE" ]]', text)
        self.assertIn('/opt/opikvm-releases', text)
        runtime = (ROOT / 'scripts/install_runtime.py').read_text()
        self.assertIn('os.replace(pointer, self.live)', runtime)
        self.assertIn('--finalize-bootstrap', runtime)
        self.assertIn('systemctl enable --now ssh', text)

    def test_sandbox_does_not_make_entire_run_writable_to_web(self):
        text = (ROOT / 'systemd/opikvm.service').read_text()
        paths = next(line for line in text.splitlines() if line.startswith('ReadWritePaths='))
        self.assertNotIn('/run', paths.split('=', 1)[1].split())
        self.assertIn('/run/opikvm-network.lock', paths)
        network = (ROOT / 'systemd/opikvm-network.service').read_text()
        self.assertIn('/run/opikvm-network.lock', network)

    def test_diagnostics_do_not_read_secret_files(self):
        text = (ROOT / "scripts/diagnose.sh").read_text()
        self.assertNotIn("cat /etc/opikvm.env", text)
        self.assertNotIn("state.json", text)

    def test_update_is_fast_forward_only_and_restarts_runtime(self):
        text = (ROOT / "scripts/update.sh").read_text()
        self.assertIn("/usr/local/sbin/opikvm-update", text)
        self.assertNotIn("scripts/install.sh", text)
        self.assertNotIn("git pull", text)
        self.assertNotIn("systemctl restart", text)
        updater = (ROOT / "src/opikvm/updater.py").read_text()
        self.assertIn('"merge-base", "--is-ancestor"', updater)
        self.assertNotIn('"opikvm-network.service"', updater)
        self.assertNotIn('"opikvm-gadget.service"', updater)


if __name__ == "__main__":
    unittest.main()
