import json
import unittest
from pathlib import Path
from unittest.mock import patch
import test_connection_setup as setup_fixture
from opikvm.api import runtime
from opikvm.system import HelperClient, SystemActionError


def outcome(phase='unchanged', resolved=True):
    return dict(job_id='a'*32, phase=phase, installed_sha='b'*40,
                available_sha='b'*40, resolved=resolved, can_continue=False,
                acknowledged=False, error=None)


class SetupUpdateTests(unittest.TestCase):
    real_update_state = True
    make_client = setup_fixture.ConnectionSetupTests.make_client
    setUp = setup_fixture.ConnectionSetupTests.setUp
    def test_update_status_is_read_only_and_gate_is_authoritative(self):
        with patch.object(runtime, 'helper') as helper, \
                patch.object(runtime.network, 'status', return_value={'mode':'other'}), \
                patch.object(runtime.network, 'lan_ready', return_value=True), \
                patch.object(runtime.tailscale, 'status', return_value={
                    'state':'Running','connected':True,'own_ips':['100.99.0.40'],'tls':{'ready':True}}):
            helper.setup_update_status.return_value = outcome('checking', False)
            result=self.client.get('/api/setup/update/status',headers=self.headers)
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json(), outcome('checking', False))
            helper.setup_update_check.assert_not_called()
            self.assertEqual(self.client.get('/api/setup/status',headers=self.headers).json()['setup']['step'],'update')
            self.assertEqual(self.client.post('/api/setup/verify',headers=self.headers,json={'resolved':True}).status_code,409)
            helper.setup_update_status.return_value = outcome()
            self.assertEqual(self.client.post('/api/setup/verify',headers=self.headers).status_code,200)

    def test_running_tailscale_rejects_login_without_root_action(self):
        with patch.object(runtime, 'helper') as helper, \
                patch.object(runtime.tailscale, 'status', return_value={'state': 'Running', 'connected': True}):
            result = self.client.post('/api/tailscale/login', headers=self.headers, json={'retry': True})
            self.assertEqual(result.status_code, 409)
            helper.tailscale_login.assert_not_called()
            helper.tailscale_login_retry.assert_not_called()


class UpdateHelperTests(unittest.TestCase):
    def test_terminal_update_payload_invariants_fail_closed(self):
        failures = [
            dict(outcome('updated'), available_sha=None),
            dict(outcome('updated'), available_sha='c' * 40),
            dict(outcome(), acknowledged=True),
            dict(outcome(), can_continue=True),
            dict(outcome('failed', False), acknowledged=True, can_continue=True),
            dict(outcome('failed'), acknowledged=True, can_continue=False),
        ]
        helper = HelperClient('/fixture/helper')
        for value in failures:
            with self.subTest(value=value), patch.object(helper, '_run', return_value=json.dumps(value)):
                with self.assertRaises(SystemActionError):
                    helper.setup_update_status()

    def test_web_sandbox_allows_fixed_root_update_state_boundary(self):
        unit = (Path(__file__).resolve().parents[1] / 'systemd/opikvm.service').read_text()
        paths = next(line for line in unit.splitlines() if line.startswith('ReadWritePaths=')).split('=', 1)[1].split()
        self.assertIn('/var/lib/opikvm-update', paths)
        from opikvm.tailscale_enrollment import Enrollment
        self.assertEqual(Enrollment().lock.parent, Enrollment().directory)

    def test_shell_dispatch_is_fixed_and_factory_guarded(self):
        text = (Path(__file__).resolve().parents[1] / 'scripts/opikvm-helper.sh').read_text()
        guard = text.split('case "$command" in', 2)[1]
        for action in ['setup-update-status', 'setup-update-check', 'setup-update-continue']:
            self.assertIn(action, guard)
        for flag in ['--setup-status', '--setup-check', '--setup-continue']:
            self.assertIn('/usr/local/sbin/opikvm-update ' + flag, text)

    def test_fixed_actions_validate_shape_and_never_echo_root_secrets(self):
        calls=[]
        def runner(args, **kw):
            calls.append(args)
            return type('Result',(),{'stdout':json.dumps(outcome())})()
        helper=HelperClient('/fixture/helper',runner)
        self.assertTrue(hasattr(helper, 'setup_update_status'), 'setup update helper contract missing')
        self.assertEqual(helper.setup_update_status(),outcome())
        self.assertEqual(calls[-1][-1],'setup-update-status')
        helper.setup_update_check()
        self.assertEqual(calls[-1][-1],'setup-update-check')
        helper.setup_update_continue('a'*32)
        self.assertEqual(calls[-1][-2:],['setup-update-continue','a'*32])
        with self.assertRaises(SystemActionError): helper.setup_update_continue('../escape')
        for bad in [dict(outcome(),resolved='yes'),dict(outcome(),phase='activating'),
                    dict(outcome(),installed_sha='wrong'),dict(outcome(),error='https://secret.invalid/token')]:
            with patch.object(helper,'_run',return_value=json.dumps(bad)):
                with self.assertRaises(SystemActionError): helper.setup_update_status()
