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

    def _run(self, *args: str, stdin: str | None = None, timeout: int = 90) -> str:
        command = ["sudo", "-n", self.helper_path, *args]
        try:
            result = self.runner(command, check=True, capture_output=True, text=True, timeout=timeout, input=stdin)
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

    @classmethod
    def _update_result(cls, output: str) -> dict:
        value = cls._json_result(output)
        fields = {'job_id', 'phase', 'installed_sha', 'available_sha', 'resolved',
                  'can_continue', 'acknowledged', 'error'}
        active = {'queued', 'checking', 'preparing', 'activating', 'recovering'}
        failures = {'offline', 'rejected', 'failed', 'rolled_back'}
        valid = (set(value) == fields and isinstance(value.get('phase'), str)
                 and value['phase'] in active | failures | {'idle', 'unchanged', 'updated', 'rollback_failed'})
        for field, length in [('job_id', 32), ('installed_sha', 40), ('available_sha', 40)]:
            item = value.get(field)
            valid = valid and (item is None or isinstance(item, str) and re.fullmatch('[a-f0-9]{' + str(length) + '}', item))
        valid = valid and all(type(value.get(field)) is bool for field in ['resolved', 'can_continue', 'acknowledged'])
        valid = valid and value.get('error') in (None, 'Update did not complete successfully')
        if valid:
            phase = value['phase']
            if value['resolved'] or value['can_continue'] or value['acknowledged']:
                valid = bool(value['job_id'] and value['installed_sha'])
            if value['resolved']:
                valid = valid and (phase in {'unchanged', 'updated'} or phase in failures and value['acknowledged'])
            if value['can_continue'] or value['acknowledged']:
                valid = valid and phase in failures
            if phase in {'unchanged', 'updated'}:
                valid = valid and bool(value['job_id'] and value['installed_sha'])
                valid = valid and value['available_sha'] == value['installed_sha']
                valid = valid and not value['acknowledged'] and not value['can_continue']
            if value['acknowledged']:
                valid = valid and value['resolved'] and value['can_continue']
        if not valid:
            raise SystemActionError('Invalid update operation response')
        return value

    def setup_update_status(self) -> dict:
        return self._update_result(self._run('setup-update-status', timeout=12))

    def setup_update_check(self) -> dict:
        return self._update_result(self._run('setup-update-check', timeout=12))

    def setup_update_continue(self, job_id: str) -> dict:
        if not isinstance(job_id, str) or not re.fullmatch('[a-f0-9]{32}', job_id):
            raise SystemActionError('Invalid update operation identity')
        return self._update_result(self._run('setup-update-continue', job_id, timeout=12))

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

    def tailscale_login_retry(self) -> str:
        return self._run('tailscale-login-retry')

    def apply_video(self, size: str, fps: int, quality: int) -> str:
        if size not in ALLOWED_SIZES or fps not in ALLOWED_FPS or not 2 <= quality <= 31:
            raise SystemActionError("Video settings are invalid")
        return self._run("video", size, str(fps), str(quality))
