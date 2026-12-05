from __future__ import annotations

import re
import json
import subprocess
from collections.abc import Callable


HOSTNAME_RE = re.compile(r"^(?=.{1,63}$)[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?$")
ALLOWED_SERVICES = {
    "opikvm",
    "opikvm-video",
    "opikvm-network",
    "opikvm-tailscale",
    "opikvm-gadget",
}
ALLOWED_SIZES = {"640x480", "1280x720", "1920x1080"}
ALLOWED_FPS = {10, 15, 20, 25, 30, 60}


class SystemActionError(RuntimeError):
    pass


class HelperClient:
    def __init__(
        self,
        helper_path: str,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.helper_path = helper_path
        self.runner = runner

    def _run(self, *args: str, stdin: str | None = None) -> str:
        command = ["sudo", "-n", self.helper_path, *args]
        try:
            result = self.runner(command, check=True, capture_output=True, text=True, timeout=90, input=stdin)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SystemActionError("Privileged action failed") from exc
        return result.stdout.strip()

    def restart(self, service: str) -> str:
        if service not in ALLOWED_SERVICES:
            raise SystemActionError("Service is not allowed")
        return self._run("restart", service)

    def reboot(self) -> str:
        return self._run("reboot")

    def provision(self, payload: dict) -> dict:
        return self._json_result(self._run('provision', stdin=json.dumps(payload) + '\n'))

    @staticmethod
    def _json_result(output: str) -> dict:
        try:
            result = json.loads(output)
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except ValueError:
            raise SystemActionError('Invalid privileged action response') from None

    def transaction_status(self, transaction: str) -> dict:
        if not re.fullmatch('[a-f0-9]{32}', transaction):
            raise SystemActionError('Transaction ID is invalid')
        return self._json_result(self._run('transaction-status', transaction))

    def latest_transaction(self) -> dict:
        return self._json_result(self._run('transaction-latest'))

    def set_hostname(self, hostname: str) -> str:
        if not HOSTNAME_RE.fullmatch(hostname):
            raise SystemActionError("Hostname is invalid")
        return self._run("hostname", hostname.lower())

    def complete_state(self, username: str, password: str, hostname: str) -> str:
        if not username or ":" in username or len(password) < 8 or not HOSTNAME_RE.fullmatch(hostname):
            raise SystemActionError("Onboarding credentials are invalid")
        payload = json.dumps({"username": username, "password": password, "hostname": hostname})
        return self._run("complete-state", stdin=f"{payload}\n")

    def connect_wifi(self, ssid: str, password: str, *, hidden: bool = False) -> str:
        if not ssid or len(ssid.encode("utf-8")) > 32:
            raise SystemActionError("SSID is invalid")
        if password and len(password) < 8:
            raise SystemActionError("Wi-Fi password is invalid")
        return self._run("wifi-connect", ssid, "yes" if hidden else "no", stdin=f"{password}\n")

    def setup_mode(self) -> str:
        return self._run("setup-mode")

    def tailscale_key(self, auth_key: str) -> str:
        if not auth_key.startswith("tskey-"):
            raise SystemActionError("Tailscale auth key is invalid")
        return self._run("tailscale-key", stdin=f"{auth_key}\n")

    def tailscale_login(self) -> str:
        return self._run("tailscale-login")

    def tailscale_interactive(self, ssid: str, password: str, *, hidden: bool = False) -> str:
        if not ssid or len(ssid.encode("utf-8")) > 32 or (password and len(password) < 8):
            raise SystemActionError("Wi-Fi credentials are invalid")
        return self._run("tailscale-interactive", ssid, "yes" if hidden else "no", stdin=f"{password}\n")

    def tailscale_login_url(self) -> str:
        return self._run("tailscale-login-url")

    def apply_video(self, size: str, fps: int, quality: int) -> str:
        if size not in ALLOWED_SIZES or fps not in ALLOWED_FPS or not 2 <= quality <= 31:
            raise SystemActionError("Video settings are invalid")
        return self._run("video", size, str(fps), str(quality))
