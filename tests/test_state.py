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
    def test_privileged_ensure_initializes_factory_and_load_is_pure(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            with self.assertRaises(StateError):
                store.load()
            state = store.ensure()
            self.assertTrue(state.password_change_required)
            self.assertFalse(state.onboarding_complete)
            self.assertTrue(store.authenticate('admin', '12345678'))
            self.assertEqual(state, store.load())
            self.assertEqual(state, store.ensure())

    def test_exact_legacy_migration_and_weak_completed_rollback_flag(self):
        from dataclasses import asdict
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            salt = 'ab' * 16
            def legacy(user, password, complete):
                store.path.write_text(json.dumps(dict(username=user, password_hash=store._derive(password, salt),
                    password_salt=salt, onboarding_complete=complete, hostname='keep-host')))
            legacy('123', '123', False)
            before = store.path.read_bytes()
            self.assertEqual(store.load(), store.load())
            self.assertEqual(before, store.path.read_bytes())
            migrated = store.ensure()
            self.assertEqual(migrated.username, 'admin')
            self.assertEqual(migrated.hostname, 'keep-host')
            self.assertTrue(store.authenticate('admin', '12345678'))
            legacy('custom', '12345678', True)
            self.assertTrue(store.load().password_change_required)
            store.ensure()
            self.assertFalse(json.loads(store.path.read_text())['onboarding_complete'])
            self.assertTrue(store.authenticate('custom', '12345678'))
            legacy('custom', 'custom-password', False)
            before = store.path.read_bytes()
            store.ensure()
            self.assertEqual(before, store.path.read_bytes())
            legacy('custom', 'custom-password', True)
            before = store.path.read_bytes()
            store.ensure()
            self.assertEqual(before, store.path.read_bytes())

    def test_atomic_replacement_preserves_existing_service_group_read_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            store.ensure()
            os.chmod(store.path, 0o640)
            before = store.path.stat()
            store.complete_onboarding('admin', 'changed-test-password', 'kvm-one')
            after = store.path.stat()
            self.assertEqual(stat.S_IMODE(after.st_mode), 0o640)
            self.assertEqual((after.st_uid, after.st_gid), (before.st_uid, before.st_gid))

    def test_ensure_shares_provisioning_lock_and_cannot_overwrite_committed_credentials(self):
        import threading
        import time
        from opikvm.provisioning import exclusive
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            store.ensure()
            finished = threading.Event()
            errors = []
            def ensure():
                try:
                    store.ensure()
                except Exception as exc:
                    errors.append(exc)
                finally:
                    finished.set()
            with exclusive(store.path.parent / 'provisioning.lock'):
                thread = threading.Thread(target=ensure)
                thread.start()
                time.sleep(.05)
                blocked = not finished.is_set()
                store.complete_onboarding('custom', 'changed-during-install', 'keep-host')
            thread.join(2)
            self.assertTrue(blocked)
            self.assertFalse(errors)
            self.assertTrue(finished.is_set())
            self.assertTrue(store.authenticate('custom', 'changed-during-install'))

    def test_completed_exact_old_factory_is_restricted_but_not_renamed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            salt = 'ab' * 16
            store.path.write_text(json.dumps(dict(username='123', password_hash=store._derive('123', salt),
                password_salt=salt, onboarding_complete=True, hostname='keep-host')))
            state = store.ensure()
            self.assertEqual(state.username, '123')
            self.assertEqual(store.ensure().username, '123')
            self.assertTrue(store.authenticate('123', '123'))
            self.assertTrue(state.password_change_required)
            self.assertFalse(json.loads(store.path.read_text())['onboarding_complete'])

    def test_malformed_fields_fail_closed_and_factory_replacements_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            state = store.ensure()
            from dataclasses import asdict
            for key, value in [('onboarding_complete', 'false'), ('password_hash', 'not-a-hash'),
                               ('password_salt', ''), ('hostname', 'bad host'), ('username', None)]:
                data = asdict(state)
                data[key] = value
                store.path.write_text(json.dumps(data))
                with self.assertRaises(StateError):
                    store.ensure()
            for password in ['123', '12345678']:
                with self.assertRaises(StateError):
                    store.prepare_onboarding('admin', password, 'keep-host')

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
            store.ensure()
            self.assertTrue(store.authenticate("admin", "12345678"))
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

    def test_password_only_replacement_can_preserve_a_legacy_numeric_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            state = store.prepare_onboarding('123', 'new-test-password', 'keep-host')
            self.assertEqual(state.username, '123')
            self.assertFalse(state.password_change_required)

    def test_colon_and_control_characters_cannot_be_enrolled(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ApplianceStateStore(Path(tmp) / 'state.json')
            for username in ('colon:user', 'admin\nuser', 'a' * 65):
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
