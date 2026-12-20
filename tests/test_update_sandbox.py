"""Declared sandbox contract; actual systemd namespace remains a deployment gate."""
from pathlib import Path
import unittest
from opikvm.updater import Config

ROOT = Path(__file__).resolve().parents[1]


class UpdateSandboxTests(unittest.TestCase):
    def test_update_and_recovery_allow_atomic_helper_and_credential_writes(self):
        config = Config()
        required = {str(config.platform_dir), str(config.state_dir), str(config.releases.parent),
                    str(config.credential_helper.parent), str(config.appliance_state.parent)}
        for name in ['opikvm-update.service', 'opikvm-update-recover.service']:
            with self.subTest(unit=name):
                lines = (ROOT / 'systemd' / name).read_text().splitlines()
                values = dict(line.split('=', 1) for line in lines if '=' in line and not line.startswith('#'))
                self.assertEqual(values['ProtectSystem'], 'full')
                self.assertEqual(set(values['ReadWritePaths'].split()), required)
                self.assertEqual(values['NoNewPrivileges'], 'true')
