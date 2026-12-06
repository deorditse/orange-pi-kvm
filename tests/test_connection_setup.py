"""Connection wizard admission, independent of password enrollment."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import test_app
from opikvm import app as api
from opikvm.sessions import SessionStore, LoginLimiter
from opikvm.state import ApplianceStateStore


class ConnectionSetupTests(unittest.TestCase):
    make_client = test_app.AppAuthenticationTests.make_client

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ApplianceStateStore(Path(self.tmp.name) / 'state.json')
        self.store.ensure()
        self.store.complete_onboarding('owner', 'LOCAL-test-password', 'test-kvm')
        for name, value in [('state_store', self.store), ('sessions', SessionStore()),
                            ('login_limiter', LoginLimiter()), ('verified_generation', None)]:
            patcher = patch.object(api, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = self.make_client('192.168.0.20', 'https://testserver')
        self.headers = {'Authorization': test_app.basic('owner', 'LOCAL-test-password')}

    def test_password_enrollment_does_not_authorize_operational_settings(self):
        with patch.object(api, 'helper') as helper, patch.object(api.tailscale, 'status', return_value={}):
            self.assertEqual(self.client.get('/api/settings', headers=self.headers).status_code, 403)
            self.assertEqual(self.client.post('/api/system/reboot', headers=self.headers,
                                             json={'confirm': True}).status_code, 403)
            helper.reboot.assert_not_called()

    def test_unverified_status_exposes_setup_without_hardware_diagnostics(self):
        observed = {'mode': 'other', 'state': 'connected', 'ssid': 'Actual WiFi',
                    'addresses': ['192.168.0.40/24']}
        with patch.object(api.network, 'status', return_value=observed), \
                patch.object(api.network, 'lan_ready', return_value=True), \
                patch.object(api.tailscale, 'status', return_value={'state': 'NeedsLogin', 'connected': False}), \
                patch.object(api, 'resolve_video_device', return_value=None) as video, \
                patch.object(api, '_udc_states', return_value={}) as udc:
            response = self.client.get('/api/status', headers=self.headers)
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body.get('setup'), {'complete': False, 'step': 'tailscale',
                                               'wifi_ready': True, 'tailscale_ready': False})
            self.assertEqual(body['network'], observed)
            self.assertTrue(body['onboarding_complete'])
            self.assertNotIn('keyboard', body)
            video.assert_not_called()
            udc.assert_not_called()

    def test_explicit_verification_unlocks_the_authenticated_credential_generation(self):
        running = {'state': 'Running', 'connected': True, 'own_ips': ['100.99.0.40'], 'ips': []}
        with patch.object(api.network, 'status', return_value={'mode': 'other', 'state': 'connected'}), \
                patch.object(api.network, 'lan_ready', return_value=True), \
                patch.object(api.tailscale, 'status', return_value=running) as tailnet:
            self.assertEqual(self.client.get('/api/settings', headers=self.headers).status_code, 403)
            result = self.client.post('/api/setup/verify', headers=self.headers, json={'complete': False})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()['setup'], {'complete': True, 'step': 'ready',
                                                     'wifi_ready': True, 'tailscale_ready': True})
            self.assertEqual(self.client.get('/api/settings', headers=self.headers).status_code, 200)
            self.assertTrue(self.client.get('/api/setup/status', headers=self.headers).json()['setup']['complete'])
            tailnet.return_value = {'state': 'Stopped', 'connected': False, 'own_ips': []}
            self.assertEqual(self.client.get('/api/settings', headers=self.headers).status_code, 200)


    def test_unverified_websocket_is_denied_before_input_claim(self):
        with patch.object(api, 'hid') as hid:
            with self.assertRaises(WebSocketDisconnect) as failure:
                with self.client.websocket_connect('wss://testserver/ws/input', headers={
                        **self.headers, 'Origin': 'https://testserver'}):
                    pass
            self.assertEqual(failure.exception.code, 4403)
            hid.release_all.assert_not_called()

    def test_normal_password_mutation_cannot_bypass_unverified_settings(self):
        login = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                 json={'username': 'owner', 'password': 'LOCAL-test-password'}).json()
        with patch.object(api, 'helper') as helper:
            result = self.client.post('/api/auth/password', headers={
                'Origin': 'https://testserver', 'X-CSRF-Token': login['csrf_token']}, json={
                    'current_password': 'LOCAL-test-password', 'password': 'LOCAL-next-password',
                    'password_confirmation': 'LOCAL-next-password'})
            self.assertEqual(result.status_code, 403)
            helper.provision.assert_not_called()

    def test_verification_rejects_missing_wifi_and_non_own_tailnet_evidence(self):
        running = {'state': 'Running', 'connected': True, 'own_ips': ['100.99.0.40']}
        invalid = [
            {'state': 'NeedsLogin', 'connected': True, 'own_ips': ['100.99.0.40']},
            {'state': 'Running', 'connected': 'true', 'own_ips': ['100.99.0.40']},
            {'state': 'Running', 'connected': True, 'Peer': {'remote': {'TailscaleIPs': ['100.99.0.40']}}},
            {'state': 'Running', 'connected': True, 'dashboard_url': 'https://remote.example.ts.net/'},
            {'state': 'Running', 'connected': True, 'own_ips': '100.99.0.40'},
            {'state': 'Running', 'connected': True, 'own_ips': [None, 42, '127.0.0.1', '192.168.0.1', '::1']},
        ]
        with patch.object(api.network, 'status', return_value={'mode': 'other', 'state': 'connected'}), \
                patch.object(api.network, 'lan_ready', return_value=True) as ready, \
                patch.object(api.tailscale, 'status', return_value=running) as tailnet, \
                patch.object(api, 'helper') as helper:
            for value in invalid:
                with self.subTest(value=value):
                    tailnet.return_value = value
                    response = self.client.post('/api/setup/verify', headers=self.headers,
                                                json={'complete': True, 'wifi_ready': True, 'tailscale_ready': True})
                    self.assertEqual(response.status_code, 409)
                    self.assertIsNone(api.verified_generation)
            tailnet.return_value = running
            ready.return_value = False
            self.assertEqual(self.client.post('/api/setup/verify', headers=self.headers).status_code, 409)
            helper.provision.assert_not_called()

    def test_verification_rechecks_concurrent_credential_replacement(self):
        def replaced():
            self.store.complete_onboarding('next-owner', 'LOCAL-next-password', 'test-kvm')
            return {'state': 'Running', 'connected': True, 'ips': ['100.99.0.40']}
        with patch.object(api.network, 'status', return_value={'mode': 'other', 'state': 'connected'}), \
                patch.object(api.network, 'lan_ready', return_value=True), \
                patch.object(api.tailscale, 'status', side_effect=replaced):
            self.assertEqual(self.client.post('/api/setup/verify', headers=self.headers).status_code, 409)
            self.assertIsNone(api.verified_generation)

    def test_browser_verification_requires_same_origin_and_csrf(self):
        login = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                 json={'username': 'owner', 'password': 'LOCAL-test-password'}).json()
        good = {'Origin': 'https://testserver', 'X-CSRF-Token': login['csrf_token']}
        with patch.object(api.network, 'status', return_value={'mode': 'other', 'state': 'connected'}), \
                patch.object(api.network, 'lan_ready', return_value=True), \
                patch.object(api.tailscale, 'status', return_value={
                    'state': 'Running', 'connected': True, 'own_ips': ['100.99.0.40']}):
            for headers in ({}, {'Origin': 'https://testserver'},
                            {**good, 'Origin': 'https://evil.example'},
                            {**good, 'X-CSRF-Token': 'invalid'}):
                with self.subTest(headers=list(headers)):
                    self.assertEqual(self.client.post('/api/setup/verify', headers=headers).status_code, 403)
                    self.assertIsNone(api.verified_generation)
            self.assertEqual(self.client.post('/api/setup/verify', headers=good).status_code, 200)
            self.assertEqual(self.client.post('/api/auth/logout', headers=good).status_code, 200)
            self.assertEqual(api.verified_generation, api._generation(self.store.load()))

    def test_non_setup_aliases_stream_and_administration_are_all_denied(self):
        routes = [('/api/settings', 'GET'), ('/api/settings', 'POST'),
                  ('/api/settings/credentials', 'POST'), ('/api/settings/hostname', 'POST'),
                  ('/api/setup/complete', 'POST'), ('/api/updates/status', 'GET'),
                  ('/api/system/reboot', 'POST'), ('/api/system/services', 'GET'),
                  ('/api/system/service', 'POST'), ('/stream.mjpeg', 'GET')]
        with patch.object(api, 'helper') as helper, patch.object(api, 'video') as video:
            for path, method in routes:
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.client.request(method, path, headers=self.headers).status_code, 403)
            self.assertEqual(helper.mock_calls, [])
            self.assertEqual(video.mock_calls, [])

    def test_setup_network_recovery_and_enrollment_routes_remain_usable(self):
        transaction = 'a' * 32
        with patch.object(api.network, 'scan', return_value=[{'ssid': 'Actual WiFi', 'signal': 80}]), \
                patch.object(api, 'helper') as helper, \
                patch.object(api.tailscale, 'status', return_value={'state': 'NeedsLogin', 'connected': False}):
            helper.provision.return_value = {'id': transaction, 'state': 'pending'}
            helper.latest_transaction.return_value = {'id': transaction, 'state': 'pending'}
            helper.transaction_status.return_value = {'id': transaction, 'state': 'success'}
            helper.tailscale_login.return_value = 'https://login.tailscale.com/a/local-fixture'
            self.assertEqual(self.client.get('/api/network/scan', headers=self.headers).status_code, 200)
            self.assertEqual(self.client.post('/api/network/connect', headers=self.headers, json={
                'ssid': 'Actual WiFi', 'wifi_password': 'LOCAL-wifi-password'}).status_code, 202)
            for path in ('/api/network/transaction', '/api/network/transactions/' + transaction, '/api/tailscale/status'):
                self.assertEqual(self.client.get(path, headers=self.headers).status_code, 200)
            self.assertEqual(self.client.post('/api/tailscale/login', headers=self.headers).status_code, 200)

    def test_verification_does_not_write_account_and_restart_or_rotation_require_recheck(self):
        before = self.store.path.read_bytes()
        with patch.object(api.network, 'status', return_value={'mode': 'other', 'state': 'connected'}), \
                patch.object(api.network, 'lan_ready', return_value=True), \
                patch.object(api.tailscale, 'status', return_value={
                    'state': 'Running', 'connected': True, 'own_ips': ['fd7a:115c:a1e0::1234']}):
            self.assertEqual(self.client.post('/api/setup/verify', headers=self.headers).status_code, 200)
            self.assertEqual(self.store.path.read_bytes(), before)
            previous = api.verified_generation
            api.verified_generation = None
            self.assertEqual(self.client.get('/api/settings', headers=self.headers).status_code, 403)
            api.verified_generation = previous
            self.store.complete_onboarding('next-owner', 'LOCAL-next-password', 'test-kvm')
            next_headers = {'Authorization': test_app.basic('next-owner', 'LOCAL-next-password')}
            self.assertEqual(self.client.get('/api/settings', headers=next_headers).status_code, 403)


if __name__ == '__main__':
    unittest.main()
