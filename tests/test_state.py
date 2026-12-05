import json
import stat
import sys
import tempfile
import unittest
import os
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opikvm.state import ApplianceStateStore, StateError


class ApplianceStateStoreTests(unittest.TestCase):
    def test_credential_commit_fsyncs_the_containing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            synced = []
            fsync = os.fsync
            def observe(fd):
                synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
                fsync(fd)
            with patch('opikvm.state.os.fsync', side_effect=observe):
                store.complete_onboarding('admin', 'long-password', 'kvm-one')
            self.assertIn(True, synced)

    def test_default_credentials_only_before_onboarding(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            store = ApplianceStateStore(path)
            self.assertTrue(store.authenticate("123", "123"))
            store.complete_onboarding("admin", "long-password", "orangepi-kvm")
            self.assertFalse(store.authenticate("123", "123"))
            self.assertTrue(store.authenticate("admin", "long-password"))
            self.assertEqual(store.load().hostname, "orangepi-kvm")

    def test_plaintext_password_is_not_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            store = ApplianceStateStore(path)
            store.complete_onboarding("admin", "do-not-store-me", "kvm-one")
            text = path.read_text()
            self.assertNotIn("do-not-store-me", text)
            self.assertIn("password_hash", json.loads(text))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_rejects_defaults_and_invalid_hostname(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / "state.json")
            with self.assertRaises(StateError):
                store.complete_onboarding("123", "123", "orangepi-kvm")
            with self.assertRaises(StateError):
                store.complete_onboarding("admin", "long-password", "bad host")

    def test_corrupt_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("not-json")
            with self.assertRaises(StateError):
                ApplianceStateStore(path).load()

    def test_default_username_and_control_characters_cannot_be_enrolled(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            for username in ('123', 'admin\nuser', 'a' * 65):
                with self.assertRaises(StateError):
                    store.complete_onboarding(username, 'long-password', 'kvm-one')

    def test_enrolled_unicode_username_can_reauthenticate(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            store.complete_onboarding('администратор', 'long-password', 'kvm-one')
            self.assertTrue(store.authenticate('администратор', 'long-password'))
            self.assertFalse(store.authenticate('другой', 'long-password'))


if __name__ == "__main__":
    unittest.main()
