"""Read-only API boundary fixtures; every appliance service is a disposable fake."""
import collections
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_app
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from opikvm import app as composition
from opikvm.api import access, common, control, onboarding, runtime
from opikvm.sessions import SessionStore, LoginLimiter, COOKIE_NAME
from opikvm.state import ApplianceStateStore
from test_route_architecture import INVENTORY


class RouteBoundaryTests(unittest.TestCase):
    make_client = test_app.AppAuthenticationTests.make_client

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = ApplianceStateStore(Path(temporary.name) / 'account.json')
        self.store.ensure()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.fakes = {}
        values = {'state_store': self.store, 'sessions': SessionStore(), 'login_limiter': LoginLimiter(),
                  'verified_generation': None, 'input_session_active': False}
        for name in ('helper', 'hid', 'video', 'network', 'tailscale'):
            self.fakes[name] = values[name] = Mock()
        for name, value in values.items():
            self.stack.enter_context(patch.object(runtime, name, value))
        self.fakes['network'].login_path.return_value = 'lan:wlan0'
        self.fakes['network'].status.return_value = {'mode': 'other', 'state': 'connected'}
        self.fakes['network'].lan_ready.return_value = True
        self.fakes['tailscale'].status.return_value = {'state': 'NeedsLogin', 'connected': False}
        self.client = self.make_client('192.168.0.20', 'https://testserver')

    def authenticate(self, role):
        password = '12345678'
        if role not in {'anonymous', 'restricted'}:
            password = 'LOCAL-fixture-password'
            self.store.complete_onboarding('admin', password, 'fixture-kvm')
        if role.startswith('verified'):
            runtime.verified_generation = access._generation(self.store.load())
        if role == 'verified_basic':
            return {'Authorization': test_app.basic('admin', password)}
        if role == 'anonymous':
            return {}
        result = self.client.post('/api/auth/login', headers={'Origin': 'https://testserver'},
                                  json={'username': 'admin', 'password': password})
        self.assertEqual(result.status_code, 200)
        return {'Origin': 'https://testserver', 'X-CSRF-Token': result.json()['csrf_token']}

    def test_control_http_role_matrix_denies_before_invalid_body_without_side_effects(self):
        for role, expected in [('anonymous', 401), ('restricted', 403), ('unverified', 403)]:
            with self.subTest(role=role):
                self.client.cookies.clear()
                self.store.reset_onboarding()
                runtime.verified_generation = None
                headers = self.authenticate(role)
                for fake in self.fakes.values():
                    fake.reset_mock()
                for method, path in INVENTORY['control']:
                    if method == 'WEBSOCKET':
                        continue
                    with self.subTest(role=role, method=method, path=path):
                        result = self.client.request(method, path, headers=headers,
                            content='{"password":"DO-NOT-ECHO"',
                            extensions={})
                        self.assertEqual(result.status_code, expected)
                        self.assertNotIn('DO-NOT-ECHO', result.text)
                for name in ('helper', 'hid', 'video', 'tailscale'):
                    self.assertEqual(self.fakes[name].mock_calls, [], name)

    def test_verified_cookie_and_non_browser_basic_reach_control_validation(self):
        for role in ('verified_cookie', 'verified_basic'):
            with self.subTest(role=role):
                self.client.cookies.clear()
                headers = self.authenticate(role)
                for method, path in INVENTORY['control']:
                    if method == 'POST':
                        result = self.client.post(path, headers=headers, json={})
                        self.assertEqual(result.status_code, 400 if path == '/api/system/reboot' else 422, path)
                self.assertEqual(self.client.get('/api/settings', headers=headers).status_code, 200)
                self.assertEqual(self.fakes['helper'].mock_calls, [])
                self.assertEqual(self.fakes['hid'].mock_calls, [])
                self.assertEqual(self.fakes['video'].mock_calls, [])

    def test_control_router_itself_has_admission_before_body_validation(self):
        standalone = FastAPI()
        standalone.include_router(control.router)
        with TestClient(standalone, base_url='https://testserver') as client:
            for role, expected in [('anonymous', 401), ('restricted', 403), ('unverified', 403)]:
                self.store.reset_onboarding()
                runtime.verified_generation = None
                if role != 'anonymous':
                    password = '12345678'
                    if role == 'unverified':
                        password = 'LOCAL-fixture-password'
                        self.store.complete_onboarding('admin', password, 'fixture-kvm')
                    headers = {'Authorization': test_app.basic('admin', password)}
                else:
                    headers = {}
                for method, path in INVENTORY['control']:
                    if method == 'POST':
                        with self.subTest(role=role, path=path):
                            self.assertEqual(client.post(path, headers=headers, json={}).status_code, expected)
        for name in ('helper', 'hid', 'video'):
            self.assertEqual(self.fakes[name].mock_calls, [])

    def test_unverified_websocket_checks_origin_and_proof_before_accept_lock_or_hid(self):
        self.authenticate('unverified')
        for origin, bad_cookie, expected in [(None, False, 4403), ('https://evil.invalid', False, 4403),
                                              ('https://testserver', True, 4401), ('https://testserver', False, 4403)]:
            with self.subTest(origin=origin, bad_cookie=bad_cookie):
                headers = {} if origin is None else {'Origin': origin}
                cookies = dict(self.client.cookies)
                if bad_cookie:
                    self.client.cookies.set(COOKIE_NAME, 'invalid')
                lock = Mock()
                with patch.object(runtime, 'input_session_lock', lock):
                    with self.assertRaises(WebSocketDisconnect) as failure:
                        with self.client.websocket_connect('wss://testserver/ws/input', headers=headers):
                            self.fail('Unverified socket accepted')
                self.assertEqual(failure.exception.code, expected)
                self.assertEqual(lock.mock_calls, [])
                self.assertFalse(runtime.input_session_active)
                self.assertEqual(self.fakes['hid'].mock_calls, [])
                self.client.cookies.clear()
                self.client.cookies.update(cookies)

    def test_transaction_admission_is_exact_and_unknown_setup_names_do_not_inherit_it(self):
        headers = self.authenticate('unverified')
        self.fakes['helper'].transaction_status.return_value = {'state': 'success'}
        for suffix in ('a' * 31, 'a' * 33, 'A' * 32, 'g' * 32):
            self.assertEqual(self.client.get('/api/network/transactions/' + suffix, headers=headers).status_code, 403)
        for method, path in [('POST', '/api/network/transactions/' + 'a' * 32),
                             ('POST', '/api/setup/status'), ('GET', '/api/setup/unknown'),
                             ('GET', '/api/system/services'), ('POST', '/api/system/service')]:
            self.assertEqual(self.client.request(method, path, headers=headers, json={}).status_code, 403)
        self.fakes['helper'].transaction_status.assert_not_called()
        self.assertEqual(self.client.get('/api/network/transactions/' + 'a' * 32, headers=headers).status_code, 200)
        self.fakes['helper'].transaction_status.assert_called_once_with('a' * 32)

    def test_shared_runtime_identity_and_assets_preserve_the_real_web_root(self):
        for module in (access, onboarding, control, common):
            self.assertIs(module.runtime, runtime)
        root = Path(composition.__file__).resolve().parents[2] / 'web'
        for path, filename in [('/', 'index.html'), ('/app.js', 'app.js'), ('/style.css', 'style.css')]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, (root / filename).read_bytes())
        self.assertEqual(self.client.get('/').headers['cache-control'], 'no-store')


if __name__ == '__main__':
    unittest.main()
