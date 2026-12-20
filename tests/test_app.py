import base64
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

_TEMP = tempfile.TemporaryDirectory()
os.environ["KVM_PASSWORD"] = "123"
os.environ["KVM_STATE_PATH"] = str(Path(_TEMP.name) / "state.json")

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from opikvm import app as composition
from opikvm.api import runtime, access, common, control


def basic(username: str, password: str) -> str:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


def update_outcome():
    return dict(job_id='a' * 32, phase='unchanged', installed_sha='b' * 40,
                available_sha='b' * 40, resolved=True, can_continue=False,
                acknowledged=False, error=None)


class AppAuthenticationTests(unittest.TestCase):
    def make_client(self, peer="127.0.0.1", base_url="http://testserver"):
        # Security subjects start with the orthogonal root-update prerequisite
        # resolved; update API subjects explicitly exercise the real adapter.
        if not getattr(self, 'real_update_state', False):
            update = patch.object(access, '_setup_update_state', return_value=update_outcome())
            update.start()
            self.addCleanup(update.stop)
        async def wrapped(scope, receive, send):
            scope['client'] = (peer, 12345)
            await composition.app(scope, receive, send)
        return TestClient(wrapped, base_url=base_url)

    def setUp(self):
        runtime.verified_generation = None
        self.addCleanup(setattr, runtime, 'verified_generation', None)
        runtime.state_store.reset_onboarding()
        self.client = self.make_client()
        network_state = patch.object(runtime.network, 'status', return_value={'mode':'setup','state':'connected','interface':'wlan0'})
        network_state.start()
        self.addCleanup(network_state.stop)

    def test_defaults_are_rejected_outside_setup_network(self):
        response = self.client.get("/api/status", headers={"Authorization": basic("admin", "12345678"), "X-Real-IP": "10.0.0.20"})
        self.assertEqual(response.status_code, 403)

    def test_setup_subnet_alone_does_not_authorize_defaults_without_active_ap(self):
        headers = {'Authorization':basic('admin','12345678'), 'X-Real-IP':'192.168.4.20'}
        with patch.object(runtime.network, 'status', return_value={'mode':'other','connection':'home-network'}):
            self.assertEqual(self.client.get('/api/status', headers=headers).status_code, 403)

    def test_defaults_open_setup_ui_but_not_management(self):
        headers = {"Authorization": basic("admin", "12345678"), "X-Real-IP": "192.168.4.20"}
        self.assertEqual(self.client.get("/", headers=headers).status_code, 200)
        response = self.client.post("/api/system/reboot", headers=headers, json={"confirm": True})
        self.assertEqual(response.status_code, 403)

    def test_replacement_credentials_work_from_lan(self):
        runtime.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        self.assertEqual(self.client.get("/", headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/api/system/reboot", headers=headers, json={"confirm": False}).status_code, 400)

    def test_setup_validates_before_privileged_actions(self):
        runtime.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "192.168.4.20"}
        fake_helper = Mock()
        with patch.object(runtime, "helper", fake_helper):
            response = self.client.post("/api/setup/complete", headers=headers, json={
                "ssid": "Office", "wifi_password": "wifi-pass", "username": "123",
                "password": "12345678", "hostname": "bad host", "tailscale_auth_key": "tskey-auth-example",
            })
        self.assertEqual(response.status_code, 400)
        fake_helper.connect_wifi.assert_not_called()

    def test_successful_setup_is_independent_of_tailscale_and_queues_transaction(self):
        runtime.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "192.168.4.20"}
        fake_helper = Mock()
        fake_helper.provision.return_value = {"id": "a" * 32, "state": "pending", "reauthenticate": True}
        fake_tailscale = Mock()
        fake_tailscale.status.return_value = {"connected": True}
        with patch.object(runtime, "helper", fake_helper), patch.object(runtime, "tailscale", fake_tailscale):
            response = self.client.post("/api/setup/complete", headers=headers, json={
                "ssid": "Office", "wifi_password": "wifi-pass", "username": "admin",
                "password": "long-password", "hostname": "orangepi-kvm", "current_password": "long-password",
            })
        self.assertEqual(response.status_code, 202)
        fake_helper.provision.assert_called_once()
        fake_helper.tailscale_key.assert_not_called()
        fake_tailscale.status.assert_not_called()

    def test_interactive_login_url_is_available_after_onboarding(self):
        runtime.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        fake_helper = Mock()
        fake_helper.tailscale_login_url.return_value = "https://login.tailscale.com/example"
        with patch.object(runtime, "helper", fake_helper):
            response = self.client.get("/api/tailscale/login-url", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["url"], "https://login.tailscale.com/example")

    def test_completed_device_can_be_reconfigured_with_current_credentials(self):
        runtime.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        fake_helper = Mock()
        fake_tailscale = Mock()
        fake_helper.provision.return_value = {"id": "b" * 32, "state": "pending"}
        fake_tailscale.status.return_value = {"connected": True}
        with patch.object(runtime, "helper", fake_helper), patch.object(runtime, "tailscale", fake_tailscale):
            response = self.client.post("/api/setup/complete", headers=headers, json={
                "ssid": "New Office", "wifi_password": "new-wifi-pass", "username": "new-admin",
                "password": "new-long-password", "hostname": "orangepi-kvm-2", "current_password": "long-password",
            })
        self.assertEqual(response.status_code, 202)
        fake_helper.provision.assert_called_once()

    def test_completed_device_can_request_a_new_tailscale_login_url(self):
        runtime.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        fake_helper = Mock()
        fake_helper.tailscale_login.return_value = "Open https://login.tailscale.com/example"
        with patch.object(runtime, "helper", fake_helper), \
                patch.object(runtime.tailscale, 'status', return_value={'state': 'NeedsLogin'}):
            response = self.client.post("/api/tailscale/login", headers=headers, json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["url"], "https://login.tailscale.com/example")
        fake_helper.tailscale_interactive.assert_not_called()

    def test_mouse_values_are_bounded_and_non_integers_rejected(self):
        self.assertEqual(control._bounded_input_int(10**100, -4096, 4096), 4096)
        self.assertEqual(control._bounded_input_int(-(10**100), -4096, 4096), -4096)
        with self.assertRaises(ValueError):
            control._bounded_input_int("999999", -4096, 4096)


    def test_untrusted_forwarded_address_cannot_enable_defaults(self):
        client = self.make_client("10.0.0.20")
        response = client.get('/api/status', headers={'Authorization': basic('admin', '12345678'), 'X-Real-IP': '192.168.4.20'})
        self.assertEqual(response.status_code, 403)

    def test_bootstrap_requires_https_and_does_not_allow_defaults_on_lan(self):
        fake_helper = Mock()
        fake_helper.provision.return_value = {'ok': True, 'reauthenticate': True}
        payload = {'token': 'console-token', 'username': 'admin', 'password': 'long-password', 'hostname': 'kvm-one'}
        with patch.object(runtime, 'helper', fake_helper):
            self.assertEqual(self.client.post('/api/setup/bootstrap', json=payload).status_code, 403)
            secure = self.make_client('10.0.0.20', 'https://testserver')
            self.assertEqual(secure.get('/').status_code, 200)
            self.assertEqual(secure.post('/api/setup/bootstrap', json=payload).status_code, 200)
            self.assertEqual(secure.get('/api/status', headers={'Authorization': basic('admin', '12345678')}).status_code, 403)

    def test_settings_changes_require_current_password(self):
        runtime.state_store.complete_onboarding('admin', 'long-password', 'kvm-one')
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {'Authorization': basic('admin', 'long-password')}
        fake_helper = Mock()
        fake_helper.provision.return_value = {'ok': True, 'reauthenticate': True}
        with patch.object(runtime, 'helper', fake_helper):
            self.assertEqual(self.client.post('/api/settings', headers=headers, json={'hostname': 'kvm-two', 'current_password': 'wrong'}).status_code, 403)
            fake_helper.provision.assert_not_called()
            self.assertEqual(self.client.post('/api/settings', headers=headers, json={'hostname': 'kvm-two', 'current_password': 'long-password'}).status_code, 200)

    def test_tailscale_requires_completed_local_enrollment(self):
        headers = {'Authorization': basic('admin', '12345678'), 'X-Real-IP': '192.168.4.20'}
        with patch.object(runtime, 'helper') as fake_helper:
            self.assertEqual(self.client.post('/api/tailscale/login', headers=headers, json={}).status_code, 403)
            self.assertEqual(self.client.post('/api/tailscale/key', headers=headers, json={'auth_key': 'tskey-test'}).status_code, 403)
            fake_helper.tailscale_interactive.assert_not_called()

    def test_public_bootstrap_discovery_does_not_open_other_apis(self):
        client = self.make_client('10.0.0.20', 'https://testserver')
        self.assertEqual(client.get('/api/bootstrap/status').json(), {'complete': False, 'bootstrap_available': True})
        self.assertEqual(client.get('/api/settings').status_code, 401)
        self.assertEqual(client.get('/api/status').status_code, 401)

    def test_invalid_secret_payload_is_never_echoed_by_validation(self):
        response = self.client.post('/api/setup/bootstrap', json={'token': 'sensitive-token', 'password': 'secret'})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('sensitive-token', response.text)
        self.assertNotIn('secret', response.text)

    def test_latest_transaction_alias_and_settings_aliases(self):
        runtime.state_store.complete_onboarding('admin', 'long-password', 'kvm-one')
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {'Authorization': basic('admin', 'long-password')}
        with patch.object(runtime, 'helper') as fake_helper:
            fake_helper.provision.return_value = {'ok': True}
            fake_helper.latest_transaction.return_value = {'state': 'succeeded', 'id': 'a' * 32}
            self.assertEqual(self.client.get('/api/network/transaction', headers=headers).status_code, 200)
            self.assertEqual(self.client.post('/api/settings/hostname', headers=headers, json={'hostname': 'kvm-two', 'current_password': 'long-password'}).status_code, 200)
            self.assertEqual(self.client.post('/api/settings/credentials', headers=headers, json={'username': 'new-admin', 'password': 'new-long-password', 'current_password': 'long-password'}).status_code, 200)

    def test_updater_health_is_loopback_only_and_does_not_depend_on_credentials(self):
        self.assertEqual(self.client.get('/healthz').json(), {'status': 'ok'})
        remote = self.make_client('10.0.0.20')
        self.assertEqual(remote.get('/healthz', headers={'X-Real-IP': '127.0.0.1'}).status_code, 401)
        self.assertEqual(self.client.get('/healthz', headers={'X-Real-IP': '10.0.0.20'}).status_code, 401)

    def test_update_status_is_authenticated_and_excludes_unexpected_fields(self):
        runtime.state_store.complete_onboarding('admin', 'long-password', 'kvm-one')
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        self.assertEqual(self.client.get('/api/updates/status').status_code, 401)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'status.json'
            path.write_text('{"installed_sha":"abc", "last_check":"unchanged", "unexpected_secret":"hidden"}')
            with patch.object(control, 'UPDATE_STATUS_PATH', path):
                response = self.client.get('/api/updates/status', headers={'Authorization': basic('admin', 'long-password')})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['installed_sha'], 'abc')
                self.assertNotIn('hidden', response.text)

    def test_control_rejects_foreign_or_missing_browser_origin(self):
        runtime.state_store.complete_onboarding('admin', 'long-password', 'kvm-one')
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        for origin in ['https://attacker.invalid', 'null', None]:
            headers = {'Authorization': basic('admin', 'long-password')}
            if origin is not None:
                headers['Origin'] = origin
            with patch.object(runtime, 'hid') as controller:
                with self.assertRaises(WebSocketDisconnect):
                    with self.client.websocket_connect('/ws/input', headers=headers) as socket:
                        socket.send_json({'type':'key','code':'KeyA','down':True})
                        socket.receive_json()
                controller.keyboard.event.assert_not_called()

    def test_control_accepts_matching_browser_origin(self):
        runtime.state_store.complete_onboarding('admin', 'long-password', 'kvm-one')
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {'Authorization': basic('admin', 'long-password'), 'Origin':'http://testserver'}
        with patch.object(runtime, 'hid') as controller:
            with self.client.websocket_connect('/ws/input', headers=headers) as socket:
                socket.send_json({'type':'key','code':'KeyA','down':True})
                self.assertEqual(socket.receive_json(), {'ok':True})
            controller.keyboard.event.assert_called_once_with('KeyA', True)
            controller.release_all.assert_called()

    def test_credential_replacement_revokes_control_and_releases_input(self):
        runtime.state_store.complete_onboarding('admin', 'long-password', 'kvm-one')
        # Operational subject: connection verification is covered separately.
        runtime.verified_generation = access._generation(runtime.state_store.load())
        headers = {'Authorization': basic('admin', 'long-password'), 'Origin':'http://testserver'}
        with patch.object(runtime, 'hid') as controller:
            with self.client.websocket_connect('/ws/input', headers=headers) as socket:
                runtime.state_store.complete_onboarding('new-admin', 'new-long-password', 'kvm-one')
                socket.send_json({'type':'cad'})
                with self.assertRaises(WebSocketDisconnect):
                    socket.receive_json()
            controller.keyboard.ctrl_alt_delete.assert_not_called()
            controller.release_all.assert_called()


if __name__ == "__main__":
    unittest.main()