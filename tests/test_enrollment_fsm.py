"""Enrollment attempt transitions; disposable flock/metadata, fake CLI only."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from opikvm.tailscale import TailscaleClient
from opikvm.tailscale_enrollment import Enrollment


DUMMY_URL = 'https://login.tailscale.com/a/FIXTURE-NOT-AN-AUTHORIZATION'


class EnrollmentTransport(Enrollment):
    def __init__(self, directory):
        super().__init__(directory, directory / 'login.lock', expected_uid=os.getuid())
        self.raw = {'BackendState': 'NeedsLogin', 'AuthURL': ''}
        self.calls = []
        self.on_up = None

    def command(self, args, timeout=3):
        self.calls.append((list(args), timeout))
        if args == ['/usr/bin/tailscale', 'status', '--json']:
            return json.dumps(self.raw)
        if args == ['/usr/bin/tailscale', 'up']:
            if self.on_up:
                self.on_up()
            return ''
        raise AssertionError('Unexpected command: %r' % args)


class EnrollmentFSMTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.item = EnrollmentTransport(self.folder)
        # TLS is a separate subsystem; never read host TLS publication paths.
        self.tls_patch = patch('opikvm.tailscale.read_tls_status', return_value={'ready': False})
        self.tls_patch.start()
        self.addCleanup(self.tls_patch.stop)
        self.client_calls = []

        def run_command(args, **kwargs):
            self.client_calls.append(list(args))
            self.assertEqual(args, ['tailscale', 'status', '--json'])
            return SimpleNamespace(stdout=json.dumps(self.item.raw))

        self.client = TailscaleClient(run_command)
        self.client.login_state_path = self.item.metadata

    def up_calls(self, item=None):
        return [call for call in (item or self.item).calls if call[0] == ['/usr/bin/tailscale', 'up']]

    def assert_phase(self, phase):
        self.assertEqual(json.loads(self.item.metadata.read_text()), {'phase': phase})
        self.assertNotIn(DUMMY_URL, self.item.metadata.read_text())

    def test_timeout_after_published_url_is_pending_and_retry_reuses_attempt(self):
        def publish_then_timeout():
            self.assert_phase('starting')
            self.item.raw['AuthURL'] = DUMMY_URL
            raise subprocess.TimeoutExpired(['/usr/bin/tailscale', 'up'], 8)

        self.item.on_up = publish_then_timeout
        self.assertEqual(self.item.login(), DUMMY_URL)
        self.assert_phase('pending')
        before = self.item.metadata.read_bytes()
        for retry in [False, True]:
            self.assertEqual(self.item.login(retry=retry), DUMMY_URL)
            self.assertEqual(self.client.status()['login_state'], 'pending')
        self.assertEqual(self.item.metadata.read_bytes(), before)
        self.assertEqual(self.up_calls(), [(['/usr/bin/tailscale', 'up'], 8)])

    def test_daemon_running_during_up_persists_running_not_failed(self):
        def authorize():
            self.assert_phase('starting')
            self.item.raw = {'BackendState': 'Running', 'AuthURL': DUMMY_URL}

        self.item.on_up = authorize
        with self.assertRaisesRegex(RuntimeError, 'already authorized'):
            self.item.login()
        self.assert_phase('running')
        self.assertEqual(self.client.status()['login_state'], 'running')
        for retry in [False, True]:
            with self.assertRaisesRegex(RuntimeError, 'not required or not ready'):
                self.item.login(retry=retry)
        self.assert_phase('running')
        self.assertEqual(len(self.up_calls()), 1)

    def test_real_flock_contender_rejected_while_starting_poll_is_observational(self):
        entered = threading.Event()
        release = threading.Event()
        results = []
        failures = []

        def hold_up():
            entered.set()
            if not release.wait(5):
                raise AssertionError('fixture release deadline expired')
            self.item.raw['AuthURL'] = DUMMY_URL

        def owner():
            try:
                results.append(self.item.login())
            except BaseException as exc:
                failures.append(exc)

        self.item.on_up = hold_up
        contender = EnrollmentTransport(self.folder)
        worker = threading.Thread(target=owner, name='fixture-enrollment-owner', daemon=True)
        worker.start()
        try:
            self.assertTrue(entered.wait(3), 'owner did not reach up')
            self.assert_phase('starting')
            before = self.item.metadata.read_bytes()
            modified = self.item.metadata.stat().st_mtime_ns
            for retry in [False, True]:
                with self.assertRaisesRegex(RuntimeError, 'already active'):
                    contender.login(retry=retry)
                self.assertEqual(self.client.status()['login_state'], 'pending')
            self.assertEqual(contender.calls, [])
            self.assertEqual(self.item.metadata.read_bytes(), before)
            self.assertEqual(self.item.metadata.stat().st_mtime_ns, modified)
        finally:
            release.set()
            worker.join(6)
        self.assertFalse(worker.is_alive(), 'fixture owner failed to terminate')
        self.assertEqual(failures, [])
        self.assertEqual(results, [DUMMY_URL])
        self.assert_phase('pending')
        self.assertEqual(len(self.up_calls()), 1)
        # A fresh adapter after lock release observes the same daemon URL.
        contender.raw = dict(self.item.raw)
        self.assertEqual(contender.login(retry=True), DUMMY_URL)
        self.assertEqual(self.up_calls(contender), [])

    def test_starting_public_grace_exact_boundaries_do_not_mutate_metadata(self):
        self.item.record('starting')
        os.utime(self.item.metadata, (1000, 1000))
        before = self.item.metadata.read_bytes()
        modified = self.item.metadata.stat().st_mtime_ns
        for age, expected in [(-0.001, 'failed'), (0, 'pending'),
                              (19.999, 'pending'), (20, 'failed'), (20.001, 'failed')]:
            with self.subTest(age=age), patch('opikvm.tailscale.time.time', return_value=1000 + age):
                self.assertEqual(self.client.status()['login_state'], expected)
                self.assertEqual(self.item.metadata.read_bytes(), before)
                self.assertEqual(self.item.metadata.stat().st_mtime_ns, modified)
        self.assertEqual(self.up_calls(), [])

    def test_failed_attempt_polls_and_reload_cannot_retry_without_explicit_action(self):
        with self.assertRaisesRegex(RuntimeError, 'URL unavailable'):
            self.item.login()
        self.assert_phase('failed')
        reloaded = EnrollmentTransport(self.folder)
        for _ in range(3):
            self.assertEqual(self.client.status()['login_state'], 'failed')
            with self.assertRaisesRegex(RuntimeError, 'Explicit authorization retry required'):
                reloaded.login()
        self.assertEqual(self.up_calls(reloaded), [])
        self.assertEqual(len(self.up_calls()), 1)
        self.assert_phase('failed')

        def publish():
            reloaded.raw['AuthURL'] = DUMMY_URL

        reloaded.on_up = publish
        self.assertEqual(reloaded.login(retry=True), DUMMY_URL)
        self.assertEqual(self.up_calls(reloaded), [(['/usr/bin/tailscale', 'up'], 8)])
        self.assert_phase('pending')
