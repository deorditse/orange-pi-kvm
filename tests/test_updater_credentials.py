"""Credential authority survives real update journals and rollback fixtures."""
import json
import os
import threading

from pathlib import Path
import sys
import tempfile
import unittest

import test_updater as fixtures
from opikvm.state import ApplianceStateStore


class UpdaterCredentialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.a = fixtures.make_appliance(Path(temp.name))
        self.updater = fixtures.engine(self.a)
        self.store = ApplianceStateStore(self.updater.config.appliance_state)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_quiesce_drains_actual_old_helper_before_migration(self):
        from test_rollback_previous_credentials import OldHelperFixture
        self.store.ensure()
        old = OldHelperFixture(self, self.a['root'], self.store.path)
        fixtures.commit(self.a)
        migrate = self.updater.initialize_state
        stopped, timers, errors = [], [], []
        self.updater.stop_web = lambda: stopped.append('web')
        def finish():
            try:
                old.commit()
            except BaseException as exc:
                errors.append(exc)
        def initialize(release):
            self.assertEqual(stopped, ['web'])
            self.assertEqual(old.helper.read_bytes(), b'#!/bin/sh\nexit 75\n')
            timer = threading.Timer(0.1, finish)
            timers.append(timer)
            timer.start()
            migrate(release)
        self.updater.initialize_state = initialize
        try:
            self.assertEqual(self.updater.run(), 'updated')
        finally:
            for timer in timers:
                timer.join(6)
        self.assertEqual(errors, [])
        self.assertTrue(self.store.authenticate('operator', 'operator-new-password'))
        self.assertFalse(self.store.authenticate('admin', '12345678'))
        self.assertEqual(old.helper.read_bytes(), old.original)
        self.assertEqual(old.helper.stat().st_mode & 0o777, 0o750)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_drain_timeout_restores_old_helper_and_active_web_without_migration(self):
        self._drain_timeout(web_active=True)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux /proc FD drain')
    def test_drain_timeout_preserves_previously_inactive_web(self):
        self._drain_timeout(web_active=False)

    def _drain_timeout(self, web_active):
        from opikvm.state import drain_credential_writers
        from test_rollback_previous_credentials import OldHelperFixture
        self.store.ensure()
        before = self.store.path.read_bytes()
        old = OldHelperFixture(self, self.a['root'], self.store.path)
        fixtures.commit(self.a)
        stopped = []
        self.updater.web_state = lambda: 'active' if web_active else 'inactive'
        self.updater.stop_web = lambda: stopped.append('web')
        def initialize(release):
            self.assertEqual(old.helper.read_bytes(), b'#!/bin/sh\nexit 75\n')
            drain_credential_writers(old.helper, expected_uid=os.getuid(), proc=old.proc, timeout=0.05)
            self.fail('waiting old helper was not drained')
        self.updater.initialize_state = initialize
        self.assertEqual(self.updater.run(), 'rolled_back')
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(old.helper.read_bytes(), old.original)
        self.assertEqual(old.helper.stat().st_mode & 0o777, 0o750)
        self.assertEqual(self.a['current'].resolve().name, self.a['initial'])
        if web_active:
            self.assertEqual(stopped, ['web'])
            self.assertEqual(self.updater.restarts, [['opikvm.service']])
        else:
            self.assertEqual(stopped, ['web', 'web'])
            self.assertTrue(all('opikvm.service' not in units for units in self.updater.restarts))

    def test_isolated_migration_does_not_write_release_bytecode(self):
        release = self.a['current'].resolve()
        executable = release / '.venv/bin/python'
        executable.parent.mkdir(parents=True)
        executable.symlink_to(sys.executable)
        self.updater.initialize_state(release)
        self.assertEqual(list(release.rglob('__pycache__')), [])

    def test_corrupt_credentials_fail_closed_without_switching_candidate(self):
        self.store.path.parent.mkdir(parents=True)
        self.store.path.write_bytes(b'{broken state')
        candidate = fixtures.commit(self.a)
        observed = []
        restart = self.updater.restart
        def observe(units):
            observed.append(self.a['current'].resolve().name)
            restart(units)
        self.updater.restart = observe
        self.assertEqual(self.updater.run(), 'rolled_back')
        self.assertEqual(self.store.path.read_bytes(), b'{broken state')
        self.assertEqual(observed, [self.a['initial']])
        self.assertNotEqual(self.a['current'].resolve().name, candidate)

    def test_password_saved_after_journal_survives_candidate_health_rollback(self):
        self._credential_rollback(interrupt=False, commit_password=True)

    def test_password_saved_after_journal_survives_offline_boot_recovery(self):
        self._credential_rollback(interrupt=True, commit_password=True)

    def test_unrotated_factory_remains_restricted_after_rollback(self):
        self._credential_rollback(interrupt=False, commit_password=False)

    def _credential_rollback(self, interrupt, commit_password):
        self.store.ensure()
        candidate = fixtures.commit(self.a, '[Service]\nExecStart=/bin/false\n', 'systemd/opikvm.service')
        preserved = {}
        for name in ('etc/NetworkManager/system-connections/resume-wifi.nmconnection',
                     'etc/ssh/sshd_config', 'etc/opikvm/tls.key',
                     'var/lib/tailscale/tailscaled.state', 'etc/opikvm/video.json'):
            path = self.a['root'] / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(('preserved ' + name).encode())
            preserved[path] = path.read_bytes()
        saved = []
        def health():
            if self.a['current'].resolve().name == candidate:
                journal = json.loads((self.updater.config.state_dir / 'transaction.json').read_text())
                self.assertEqual(set(journal['platform']), {'opikvm.service'})
                if commit_password:
                    saved.append(self.store.complete_onboarding('saved-admin', 'saved-password', 'saved-host'))
                if interrupt:
                    raise KeyboardInterrupt('power loss after password commit')
                raise RuntimeError('candidate unhealthy')
        self.updater.health = health
        if interrupt:
            with self.assertRaises(KeyboardInterrupt):
                self.updater.run()
            self.a['remote'].rename(self.a['root'] / 'offline.git')
            recovered = fixtures.engine(self.a)
            self.assertEqual(recovered.run('recover'), 'recovered')
            self.assertEqual(recovered.restarts, [])
        else:
            self.assertEqual(self.updater.run(), 'rolled_back')
            self.assertEqual(self.updater.restarts, [['opikvm.service'], ['opikvm.service']])
        self.assertEqual(self.a['current'].resolve().name, self.a['initial'])
        self.assertFalse((self.updater.config.state_dir / 'transaction.json').exists())
        for path, data in preserved.items():
            self.assertEqual(path.read_bytes(), data)
        raw = json.loads(self.store.path.read_text())
        self.assertEqual(raw['onboarding_complete'], commit_password)
        if commit_password:
            self.assertEqual(self.store.load().password_hash, saved[0].password_hash)
            self.assertEqual(self.store.path.stat().st_mode & 0o777, 0o640)
            self.assertTrue(self.store.authenticate('saved-admin', 'saved-password'))
            self.assertFalse(self.store.authenticate('admin', '12345678'))
            self.assertFalse(self.store.authenticate('123', '123'))
            # Original credential fields remain readable by the older release.
            self.assertEqual(raw['username'], 'saved-admin')
            self.assertEqual(raw['password_hash'], ApplianceStateStore._derive('saved-password', raw['password_salt']))


if __name__ == '__main__':
    unittest.main()
