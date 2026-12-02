import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class PlatformFilesTests(unittest.TestCase):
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

    def test_diagnostics_do_not_read_secret_files(self):
        text = (ROOT / "scripts/diagnose.sh").read_text()
        self.assertNotIn("cat /etc/opikvm.env", text)
        self.assertNotIn("state.json", text)

    def test_update_is_fast_forward_only_and_restarts_runtime(self):
        text = (ROOT / "scripts/update.sh").read_text()
        self.assertIn("git merge --ff-only", text)
        self.assertIn("scripts/install.sh", text)
        self.assertIn("systemctl restart", text)


if __name__ == "__main__":
    unittest.main()
