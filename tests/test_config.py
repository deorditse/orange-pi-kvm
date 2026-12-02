import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.config import Settings


class SettingsTests(unittest.TestCase):
    def test_panel_credentials_are_not_loaded_from_environment(self):
        with patch.dict(os.environ, {"KVM_PASSWORD": "legacy-secret", "KVM_PASSWORD_B64": "c2VjcmV0"}, clear=False):
            settings = Settings()
            self.assertFalse(hasattr(settings, "password"))
            self.assertFalse(hasattr(settings, "user"))

    def test_valid_settings(self):
        Settings().validate()

    def test_network_settings_have_safe_defaults(self):
        settings = Settings()
        self.assertEqual(settings.setup_ssid, "OrangePi-KVM-Setup")
        self.assertEqual(settings.setup_password, "12345678")
        self.assertEqual(settings.setup_address, "192.168.4.1/24")
        self.assertLessEqual(settings.network_recovery_timeout, 90)
        settings.validate()


if __name__ == "__main__":
    unittest.main()
