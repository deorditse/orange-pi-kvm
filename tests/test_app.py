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
from opikvm import app as app_module


def basic(username: str, password: str) -> str:
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


class AppAuthenticationTests(unittest.TestCase):
    def setUp(self):
        app_module.state_store.reset_onboarding()
        self.client = TestClient(app_module.app)

    def test_defaults_are_rejected_outside_setup_network(self):
        response = self.client.get("/", headers={"Authorization": basic("123", "123"), "X-Real-IP": "10.0.0.20"})
        self.assertEqual(response.status_code, 403)

    def test_defaults_open_setup_ui_but_not_management(self):
        headers = {"Authorization": basic("123", "123"), "X-Real-IP": "192.168.4.20"}
        self.assertEqual(self.client.get("/", headers=headers).status_code, 200)
        response = self.client.post("/api/system/reboot", headers=headers, json={"confirm": True})
        self.assertEqual(response.status_code, 403)

    def test_replacement_credentials_work_from_lan(self):
        app_module.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        self.assertEqual(self.client.get("/", headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/api/system/reboot", headers=headers, json={"confirm": False}).status_code, 400)

    def test_setup_validates_before_privileged_actions(self):
        headers = {"Authorization": basic("123", "123"), "X-Real-IP": "192.168.4.20"}
        fake_helper = Mock()
        with patch.object(app_module, "helper", fake_helper):
            response = self.client.post("/api/setup/complete", headers=headers, json={
                "ssid": "Office", "wifi_password": "wifi-pass", "username": "123",
                "password": "12345678", "hostname": "bad host", "tailscale_auth_key": "tskey-auth-example",
            })
        self.assertEqual(response.status_code, 400)
        fake_helper.connect_wifi.assert_not_called()

    def test_successful_setup_commits_credentials_last(self):
        headers = {"Authorization": basic("123", "123"), "X-Real-IP": "192.168.4.20"}
        fake_helper = Mock()
        fake_tailscale = Mock()
        fake_tailscale.status.return_value = {"connected": True}
        with patch.object(app_module, "helper", fake_helper), patch.object(app_module, "tailscale", fake_tailscale):
            response = self.client.post("/api/setup/complete", headers=headers, json={
                "ssid": "Office", "wifi_password": "wifi-pass", "username": "admin",
                "password": "long-password", "hostname": "orangepi-kvm", "tailscale_auth_key": "tskey-auth-example",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(fake_helper.method_calls[-1][0], "complete_state")

    def test_interactive_login_url_is_unavailable_after_onboarding(self):
        app_module.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        fake_helper = Mock()
        fake_helper.tailscale_login_url.return_value = "https://login.tailscale.com/example"
        with patch.object(app_module, "helper", fake_helper):
            response = self.client.get("/api/tailscale/login-url", headers=headers)
        self.assertEqual(response.status_code, 409)
        fake_helper.tailscale_login_url.assert_not_called()

    def test_completed_device_can_be_reconfigured_with_current_credentials(self):
        app_module.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        fake_helper = Mock()
        fake_tailscale = Mock()
        fake_tailscale.status.return_value = {"connected": True}
        with patch.object(app_module, "helper", fake_helper), patch.object(app_module, "tailscale", fake_tailscale):
            response = self.client.post("/api/setup/complete", headers=headers, json={
                "ssid": "New Office", "wifi_password": "new-wifi-pass", "username": "new-admin",
                "password": "new-long-password", "hostname": "orangepi-kvm-2", "tailscale_auth_key": "",
            })
        self.assertEqual(response.status_code, 200)
        fake_helper.connect_wifi.assert_called_once()
        self.assertEqual(fake_helper.method_calls[-1][0], "complete_state")

    def test_completed_device_can_request_a_new_tailscale_login_url(self):
        app_module.state_store.complete_onboarding("admin", "long-password", "orangepi-kvm")
        headers = {"Authorization": basic("admin", "long-password"), "X-Real-IP": "10.0.0.20"}
        fake_helper = Mock()
        fake_helper.tailscale_login.return_value = "Open https://login.tailscale.com/example"
        with patch.object(app_module, "helper", fake_helper):
            response = self.client.post("/api/tailscale/login", headers=headers, json={
                "ssid": "ignored", "wifi_password": "", "hidden": False,
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["url"], "https://login.tailscale.com/example")
        fake_helper.tailscale_interactive.assert_not_called()

    def test_mouse_values_are_bounded_and_non_integers_rejected(self):
        self.assertEqual(app_module._bounded_input_int(10**100, -4096, 4096), 4096)
        self.assertEqual(app_module._bounded_input_int(-(10**100), -4096, 4096), -4096)
        with self.assertRaises(ValueError):
            app_module._bounded_input_int("999999", -4096, 4096)


if __name__ == "__main__":
    unittest.main()
