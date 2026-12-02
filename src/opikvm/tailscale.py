from __future__ import annotations

import json
import re
import subprocess
import os
import tempfile
from collections.abc import Callable


LOGIN_URL_RE = re.compile(r"https://login\.tailscale\.com/\S+")


class TailscaleError(RuntimeError):
    pass


class TailscaleClient:
    def __init__(self, runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> None:
        self.runner = runner

    def _run(self, args: list[str], *, secret: bool = False) -> str:
        try:
            result = self.runner(args, check=True, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            raise TailscaleError("Tailscale operation failed" if secret else f"Tailscale operation failed: {exc}") from exc
        return result.stdout.strip()

    def status(self) -> dict[str, object]:
        try:
            data = json.loads(self._run(["tailscale", "status", "--json"]))
        except (json.JSONDecodeError, TailscaleError):
            return {"available": False, "connected": False, "state": "unavailable", "ips": [], "dns_name": None}
        state = str(data.get("BackendState", "Unknown"))
        self_data = data.get("Self") or {}
        dns_name = str(self_data.get("DNSName") or "").rstrip(".") or None
        return {
            "available": True,
            "connected": state == "Running",
            "state": state,
            "ips": list(data.get("TailscaleIPs") or []),
            "dns_name": dns_name,
        }

    def up_with_key(self, auth_key: str) -> dict[str, bool]:
        if not auth_key.startswith("tskey-"):
            raise TailscaleError("Tailscale auth key is invalid")
        path = ""
        try:
            with tempfile.NamedTemporaryFile(mode="w", delete=False) as handle:
                path = handle.name
                handle.write(auth_key)
            os.chmod(path, 0o600)
            self._run(["tailscale", "up", f"--auth-key=file:{path}", "--accept-dns=true"], secret=True)
        finally:
            if path:
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
        return {"started": True}

    def login_url(self) -> str:
        output = self._run(["tailscale", "up", "--accept-dns=true"])
        match = LOGIN_URL_RE.search(output)
        if not match:
            raise TailscaleError("Tailscale did not provide an authorization URL")
        return match.group(0)
