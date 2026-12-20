import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import test_app
basic = test_app.basic
from opikvm import app as composition
from opikvm.api import runtime, access, common, control
from opikvm.sessions import SessionStore, LoginLimiter, COOKIE_NAME


class BrowserAuthTests(unittest.TestCase):
    make_client = test_app.AppAuthenticationTests.make_client

    def setUp(self):
        runtime.verified_generation = None
        self.addCleanup(setattr, runtime, 'verified_generation', None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from opikvm.state import ApplianceStateStore
        self.store = ApplianceStateStore(Path(self.tmp.name) / 'state.json')
        self.store.ensure()
        for name, value in [('state_store', self.store), ('sessions', SessionStore()),
                            ('login_limiter', LoginLimiter())]:
            patcher = patch.object(runtime, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = self.make_client('192.168.0.20', 'https://testserver')
        self.scope_patch = patch.object(access, '_transport_scope', return_value='https', create=True)
        self.scope_patch.start()
        self.addCleanup(self.scope_patch.stop)

    def login(self, client=None):
        return (client or self.client).post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                           json={'username': 'admin', 'password': '12345678'})

    def assert_connection_setup_required(self):
        self.assertIsNone(runtime.verified_generation)
        self.assertEqual(self.client.get('/api/settings').status_code, 403)
        with patch.object(runtime.network, 'status', return_value={'mode': 'setup'}), \
                patch.object(runtime.network, 'lan_ready', return_value=False), \
                patch.object(runtime.tailscale, 'status', return_value={'connected': False}):
            response = self.client.get('/api/setup/status')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['setup']['complete'])
        self.assertEqual(response.json()['setup']['step'], 'wifi')

    def test_custom_incomplete_account_retains_login_without_false_factory_hint(self):
        from dataclasses import replace
        state = self.store.prepare_onboarding('custom', 'custom-test-password', 'keep-host')
        self.store.save(replace(state, onboarding_complete=False))
        response = self.client.get('/api/auth/session')
        self.assertTrue(response.json()['password_change_required'])
        self.assertFalse(response.json()['factory_login_available'])
        response = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                    json={'username': 'custom', 'password': 'custom-test-password'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['username'], 'custom')
        self.assertTrue(response.json()['password_change_required'])

    def test_explicit_basic_uses_same_state_and_cookie_never_falls_back(self):
        self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
        # Verify only the initial generation; rotations below must invalidate it.
        runtime.verified_generation = access._generation(self.store.load())
        headers = {'Authorization': basic('admin', 'normal-test-password')}
        self.assertEqual(self.client.get('/api/settings', headers=headers).status_code, 200)
        self.client.cookies.set(COOKIE_NAME, 'invalid-test-cookie')
        self.assertEqual(self.client.get('/api/settings', headers=headers).status_code, 401)
        self.client.cookies.clear()
        self.store.complete_onboarding('admin', 'other-test-password', 'kvm-one')
        self.assertEqual(self.client.get('/api/settings', headers=headers).status_code, 401)
        self.store.reset_onboarding()
        self.assertEqual(self.client.get('/api/settings', headers={'Authorization': basic('admin', '12345678')}).status_code, 403)

    def test_existing_stream_stops_after_session_revocation(self):
        import asyncio
        from starlette.requests import Request
        self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
        # Verify only the initial generation; rotations below must invalidate it.
        runtime.verified_generation = access._generation(self.store.load())
        self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                         json={'username': 'admin', 'password': 'normal-test-password'})
        token = self.client.cookies.get(COOKIE_NAME)
        request = Request({'type': 'http', 'method': 'GET', 'scheme': 'https', 'path': '/stream.mjpeg',
                           'query_string': b'', 'headers': [(b'host', b'testserver'), (b'cookie', (COOKIE_NAME + '=' + token).encode())],
                           'client': ('192.168.0.20', 12345), 'server': ('testserver', 443)})
        async def frames():
            yield b'first'
            yield b'second'
        async def check():
            with patch.object(runtime.video, 'frames', frames):
                response = await control.stream(request)
                self.assertEqual(await response.body_iterator.__anext__(), b'first')
                runtime.sessions.revoke_all()
                with self.assertRaises(StopAsyncIteration):
                    await response.body_iterator.__anext__()
        asyncio.run(check())

    def test_stream_admission_does_not_upgrade_old_proof_after_rotation(self):
        import asyncio
        from starlette.requests import Request
        for cookie_mode in (False, True):
            with self.subTest(cookie_mode=cookie_mode):
                self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
                # Verify only the initial generation; rotations below must invalidate it.
                runtime.verified_generation = access._generation(self.store.load())
                headers = [(b'host', b'testserver')]
                if cookie_mode:
                    token, _ = runtime.sessions.create('admin', access._generation(self.store.load()), False, 'https')
                    headers.append((b'cookie', (COOKIE_NAME + '=' + token).encode()))
                else:
                    headers.append((b'authorization', basic('admin', 'normal-test-password').encode()))
                request = Request({'type': 'http', 'method': 'GET', 'scheme': 'https', 'path': '/stream.mjpeg',
                                   'query_string': b'', 'headers': headers,
                                   'client': ('192.168.0.20', 12345), 'server': ('testserver', 443)})
                original_require = access.require
                def rotate_after_authentication(request, **kwargs):
                    admitted = original_require(request, **kwargs)
                    self.store.complete_onboarding('admin', 'other-test-password', 'kvm-one')
                    return admitted
                async def frames():
                    yield b'forbidden-frame'
                async def check():
                    with patch.object(access, 'require', side_effect=rotate_after_authentication), patch.object(runtime.video, 'frames', frames):
                        response = await control.stream(request)
                        self.assertEqual([frame async for frame in response.body_iterator], [])
                asyncio.run(check())

    def test_websocket_admission_does_not_upgrade_old_basic_proof_after_rotation(self):
        from starlette.websockets import WebSocketDisconnect
        self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
        # Verify only the initial generation; rotations below must invalidate it.
        runtime.verified_generation = access._generation(self.store.load())
        original_require = runtime.auth.require_websocket
        async def rotate_after_authentication(websocket):
            admitted = await original_require(websocket)
            self.store.complete_onboarding('admin', 'other-test-password', 'kvm-one')
            return admitted
        with patch.object(runtime.auth, 'require_websocket', side_effect=rotate_after_authentication), patch.object(runtime, 'hid') as hid:
            with self.client.websocket_connect('wss://testserver/ws/input', headers={
                    'Origin': 'https://testserver', 'Authorization': basic('admin', 'normal-test-password')}) as ws:
                ws.send_json({'type': 'cad'})
                with self.assertRaises(WebSocketDisconnect):
                    ws.receive_json()
            hid.keyboard.ctrl_alt_delete.assert_not_called()

    def test_login_does_not_upgrade_old_proof_to_concurrently_replaced_generation(self):
        def concurrent_rotation(username, password):
            self.store.complete_onboarding('admin', 'other-test-password', 'kvm-one')
            return True
        with patch.object(self.store, 'authenticate', side_effect=concurrent_rotation):
            response = self.login()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(runtime.sessions.entries), 0)

    def test_password_save_does_not_mint_session_for_an_unrelated_later_replacement(self):
        from opikvm.provisioning import Provisioner
        service = Provisioner(self.store, runner=lambda *a, **k: self.fail('No system mutation'))
        csrf = self.login().json()['csrf_token']
        def concurrent_rotation(payload):
            result = service.submit(payload)
            self.store.complete_onboarding('admin', 'other-test-password', 'orangepi-kvm')
            return result
        with patch.object(runtime.helper, 'provision', side_effect=concurrent_rotation):
            response = self.client.post('/api/auth/password', headers={'Origin': 'https://testserver', 'X-CSRF-Token': csrf},
                json={'password': 'replacement-test-password', 'password_confirmation': 'replacement-test-password', 'current_password': '12345678'})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(runtime.sessions.entries), 0)

    def test_cookie_settings_uses_principal_and_replacement_revokes_sessions(self):
        from opikvm.provisioning import Provisioner
        self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
        # Verify only the initial generation; rotations below must invalidate it.
        runtime.verified_generation = access._generation(self.store.load())
        response = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                    json={'username': 'admin', 'password': 'normal-test-password'})
        csrf = response.json()['csrf_token']
        service = Provisioner(self.store, runner=lambda *a, **k: self.fail('No hostname change'))
        with patch.object(runtime.helper, 'provision', side_effect=service.submit) as helper, patch.object(runtime, 'hid') as hid:
            response = self.client.post('/api/settings', headers={'Origin': 'https://testserver', 'X-CSRF-Token': csrf},
                json={'username': 'renamed', 'password': 'renamed-test-password', 'current_password': 'normal-test-password'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(helper.call_args.args[0]['current_username'], 'admin')
            self.assertEqual(len(runtime.sessions.entries), 0)
            hid.release_all.assert_called()
        self.assertTrue(self.store.authenticate('renamed', 'renamed-test-password'))

    def test_corrupt_state_is_service_unavailable_and_login_json_is_checked_before_parsing(self):
        response = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver', 'Content-Type': 'text/plain'},
                                   content='not-json')
        self.assertEqual(response.status_code, 415)
        self.store.path.write_text('{"onboarding_complete":true}')
        for path in ['/api/auth/session', '/api/settings']:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('password_hash', response.text)

    def test_restricted_session_gates_all_rest_and_stream_routes_before_payloads(self):
        self.login()
        allowed = {'/api/auth/session', '/api/auth/login', '/api/auth/password', '/api/auth/logout',
                   '/api/bootstrap/status', '/api/bootstrap/complete', '/api/setup/bootstrap', '/', '/app.js', '/style.css'}
        with patch.object(runtime, 'helper') as helper, patch.object(runtime, 'video') as video, patch.object(runtime, 'hid') as hid:
            for route in composition.app.routes:
                if not hasattr(route, 'methods') or route.path in allowed:
                    continue
                path = route.path.replace('{transaction}', 'a' * 32)
                for method in route.methods - {'HEAD', 'OPTIONS'}:
                    with self.subTest(path=path, method=method):
                        response = self.client.request(method, path, json={} if method == 'POST' else None)
                        self.assertEqual(response.status_code, 403)
            helper.provision.assert_not_called()
            helper.reboot.assert_not_called()
            video.frames.assert_not_called()
            hid.keyboard.event.assert_not_called()

    def test_normal_cookie_websocket_logout_and_expiry_revoke_and_release(self):
        from starlette.websockets import WebSocketDisconnect
        self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
        # Verify only the initial generation; rotations below must invalidate it.
        runtime.verified_generation = access._generation(self.store.load())
        response = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                    json={'username': 'admin', 'password': 'normal-test-password'})
        csrf = response.json()['csrf_token']
        with patch.object(runtime, 'hid') as hid:
            with self.client.websocket_connect('wss://testserver/ws/input', headers={'Origin': 'https://testserver'}) as ws:
                ws.send_json({'type': 'key', 'code': 'KeyA', 'down': True})
                self.assertEqual(ws.receive_json(), {'ok': True})
                response = self.client.post('/api/auth/logout', headers={'Origin': 'https://testserver', 'X-CSRF-Token': csrf})
                self.assertEqual(response.status_code, 200)
                ws.send_json({'type': 'cad'})
                with self.assertRaises(WebSocketDisconnect):
                    ws.receive_json()
            hid.keyboard.ctrl_alt_delete.assert_not_called()
            hid.release_all.assert_called()
        self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                         json={'username': 'admin', 'password': 'normal-test-password'})
        with patch.object(runtime, 'hid') as hid:
            with self.client.websocket_connect('wss://testserver/ws/input', headers={'Origin': 'https://testserver'}) as ws:
                runtime.sessions.clock = lambda: float('inf')
                ws.send_json({'type': 'cad'})
                with self.assertRaises(WebSocketDisconnect):
                    ws.receive_json()
            hid.keyboard.ctrl_alt_delete.assert_not_called()
            hid.release_all.assert_called()

    def test_factory_transport_requires_observed_lan_or_actual_ap_and_trusted_proxy(self):
        self.scope_patch.stop()
        for path, peer, url, expected in [('lan:wlan0', '192.168.0.20', 'https://testserver', 200),
                                        (None, '192.168.0.20', 'https://testserver', 403),
                                        (None, '100.90.1.2', 'https://testserver', 403),
                                        (None, '8.8.8.8', 'https://testserver', 403),
                                        ('lan:wlan0', '192.168.0.20', 'http://testserver', 403),
                                        ('ap:wlan0', '192.168.4.20', 'http://testserver', 200)]:
            with self.subTest(path=path, peer=peer, url=url), patch.object(runtime.network, 'login_path', return_value=path):
                client = self.make_client(peer, url)
                response = client.post('/api/auth/login', headers={'Origin': url}, json={'username': 'admin', 'password': '12345678'})
                self.assertEqual(response.status_code, expected)
                if expected == 200 and url.startswith('http:'):
                    self.assertNotIn('Secure', response.headers['set-cookie'])
                    # Even a normal AP cookie must not become a LAN session.
                    with patch.object(runtime.network, 'login_path', return_value='lan:wlan0'):
                        self.assertFalse(client.get('/api/auth/session').json()['authenticated'])
        with patch.object(runtime.network, 'login_path', return_value=None):
            remote = self.make_client('100.90.1.2', 'http://testserver')
            response = remote.post('/api/auth/login', headers={'Origin': 'https://testserver',
                'X-Real-IP': '192.168.0.20', 'X-Forwarded-Proto': 'https'}, json={'username': 'admin', 'password': '12345678'})
            self.assertEqual(response.status_code, 403)
        with patch.object(runtime.network, 'login_path', return_value='lan:wlan0') as observed:
            proxy = self.make_client('127.0.0.1', 'http://testserver')
            response = proxy.post('/api/auth/login', headers={'Origin': 'https://testserver',
                'X-Real-IP': '192.168.0.20', 'X-Forwarded-Proto': 'https'}, json={'username': 'admin', 'password': '12345678'})
            self.assertEqual(response.status_code, 200)
            observed.assert_called_with('192.168.0.20')
            self.assertIn('Secure', response.headers['set-cookie'])

    def test_password_save_canonicalizes_optional_username_and_returns_normal_session(self):
        from opikvm.provisioning import Provisioner
        service = Provisioner(self.store, runner=lambda *a, **k: self.fail('No system mutation'))
        first = self.login().json()
        other = self.make_client('192.168.0.20', 'https://testserver')
        self.login(other)
        with patch.object(runtime.helper, 'provision', side_effect=service.submit) as provision, patch.object(runtime, 'hid'):
            response = self.client.post('/api/auth/password',
                headers={'Origin': 'https://testserver', 'X-CSRF-Token': first['csrf_token']},
                json={'username': ' owner ', 'password': 'replacement-test-password',
                      'password_confirmation': 'replacement-test-password', 'current_password': '12345678'})
        self.assertTrue(self.store.authenticate('owner', 'replacement-test-password'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(provision.call_args.args[0]['username'], 'owner')
        self.assertEqual(response.json()['username'], 'owner')
        self.assertTrue(response.json()['authenticated'])
        self.assertFalse(response.json()['password_change_required'])
        self.assertNotEqual(first['csrf_token'], response.json()['csrf_token'])
        self.assert_connection_setup_required()
        self.assertFalse(other.get('/api/auth/session').json()['authenticated'])
        self.assertFalse(self.store.authenticate('admin', '12345678'))

    def test_password_save_is_atomic_preserves_login_hostname_and_replaces_sessions(self):
        from opikvm.provisioning import Provisioner
        service = Provisioner(self.store, runner=lambda *a, **k: self.fail('No system mutation'))
        first = self.login().json()
        other = self.make_client('192.168.0.20', 'https://testserver')
        self.login(other)
        payload = {'password': 'replacement-test-password', 'password_confirmation': 'replacement-test-password',
                   'current_password': '12345678'}
        headers = {'Origin': 'https://testserver', 'X-CSRF-Token': first['csrf_token']}
        with patch.object(runtime.helper, 'provision', side_effect=service.submit) as provision, patch.object(runtime, 'hid') as hid:
            self.assertEqual(self.client.post('/api/auth/password', headers=headers,
                                             json={**payload, 'password_confirmation': 'different'}).status_code, 400)
            provision.assert_not_called()
            self.assertEqual(self.client.post('/api/auth/password', headers=headers,
                                             json={**payload, 'current_password': 'wrong'}).status_code, 403)
            response = self.client.post('/api/auth/password', headers=headers, json=payload)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()['password_change_required'])
            self.assertTrue(response.json()['authenticated'])
            self.assertEqual(response.json()['username'], 'admin')
            self.assertNotEqual(first['csrf_token'], response.json()['csrf_token'])
            self.assertFalse(other.get('/api/auth/session').json()['authenticated'])
            self.assertEqual(other.get('/api/settings').status_code, 401)
            hid.release_all.assert_called()
            passed = provision.call_args.args[0]
            self.assertIs(passed['first_login'], True)
            self.assertEqual(passed['current_username'], 'admin')
            self.assertEqual(passed['hostname'], 'orangepi-kvm')
            self.assertNotIn('ssid', passed)
        self.assertTrue(self.store.authenticate('admin', payload['password']))
        self.assert_connection_setup_required()

    def test_cookie_mutations_need_origin_csrf_and_never_fall_back_to_basic(self):
        self.store.complete_onboarding('admin', 'normal-test-password', 'kvm-one')
        # Verify only the initial generation; rotations below must invalidate it.
        runtime.verified_generation = access._generation(self.store.load())
        response = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                    json={'username': 'admin', 'password': 'normal-test-password'})
        csrf = response.json()['csrf_token']
        with patch.object(runtime, 'helper') as helper:
            for headers in [{}, {'Origin': 'https://testserver'}, {'X-CSRF-Token': csrf},
                            {'Origin': 'https://evil.invalid', 'X-CSRF-Token': csrf},
                            {'Origin': 'https://testserver', 'X-CSRF-Token': 'wrong',
                             'Authorization': basic('admin', 'normal-test-password')}]:
                self.assertEqual(self.client.post('/api/system/reboot', headers=headers, json={'confirm': True}).status_code, 403)
            helper.reboot.assert_not_called()
            self.assertEqual(self.client.post('/api/system/reboot', headers={'Origin': 'https://testserver',
                             'X-CSRF-Token': csrf}, json={'confirm': True}).status_code, 200)
            helper.reboot.assert_called_once()
        response = self.client.post('/api/auth/logout', headers={'Origin': 'https://testserver', 'X-CSRF-Token': csrf})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['authenticated'])
        self.assertEqual(self.client.get('/api/settings').status_code, 401)

    def test_login_origin_json_rate_limit_and_current_password_required(self):
        for origin in [None, 'null', 'https://evil.invalid', 'https://testserver:444']:
            response = self.client.post('/api/auth/login', headers={} if origin is None else {'Origin': origin},
                                        json={'username': 'admin', 'password': '12345678'})
            self.assertEqual(response.status_code, 403)
        first = self.login().json()
        response = self.client.post('/api/auth/password', headers={'Origin': 'https://testserver', 'X-CSRF-Token': first['csrf_token']},
                                    json={'password': 'replacement-test-password', 'password_confirmation': 'replacement-test-password'})
        self.assertEqual(response.status_code, 422)
        for _ in range(5):
            self.assertEqual(self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                json={'username': 'admin', 'password': 'incorrect-test-password'}).status_code, 401)
        response = self.login()
        self.assertEqual(response.status_code, 429)
        self.assertIn('retry-after', response.headers)
        self.assertNotIn('12345678', response.text)

    def test_public_shell_and_minimal_restricted_cookie_session(self):
        response = self.client.get('/api/auth/session')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'authenticated': False, 'password_change_required': True,
                                           'factory_login_available': True})
        for path in ['/', '/app.js', '/style.css']:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('www-authenticate', response.headers)
        response = self.login()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['authenticated'])
        self.assertTrue(data['password_change_required'])
        self.assertEqual(data['username'], 'admin')
        self.assertTrue(data['csrf_token'])
        cookie = response.headers['set-cookie']
        for flag in ['HttpOnly', 'Secure', 'SameSite=strict', 'Path=/']:
            self.assertIn(flag, cookie)
        self.assertNotIn('Domain=', cookie)
        self.assertEqual(self.client.get('/api/auth/session').json(), data)
        self.assertEqual(self.client.get('/api/status').status_code, 403)
