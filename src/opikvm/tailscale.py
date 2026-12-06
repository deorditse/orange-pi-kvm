from __future__ import annotations

import json
import ipaddress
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
            if not isinstance(data, dict):
                raise TailscaleError("Malformed Tailscale status")
        except (json.JSONDecodeError, TailscaleError):
            return {"available": False, "connected": False, "state": "unavailable", "ips": [],
                    "own_ips": [], "dns_name": None, "dashboard_url": None, "device_name": None, "tailnet_name": None}
        state = data.get("BackendState", "Unknown")
        if not isinstance(state, str):
            state = "Unknown"
        self_data = data.get("Self")
        if not isinstance(self_data, dict):
            self_data = {}
        raw_dns = self_data.get("DNSName")
        dns_name = (raw_dns.rstrip(".") or None) if isinstance(raw_dns, str) else None
        raw_ips = data.get("TailscaleIPs")
        ips = [value for value in raw_ips if isinstance(value, str)] if isinstance(raw_ips, list) else []
        # Only the daemon's own IP lists are eligible; Peer is never consulted.
        self_ips = self_data.get("TailscaleIPs")
        own_ips = list(dict.fromkeys(ips + ([value for value in self_ips if isinstance(value, str)]
                                           if isinstance(self_ips, list) else [])))
        dashboard_url = None
        for value in own_ips:
            try:
                address = ipaddress.IPv4Address(value)
            except (ipaddress.AddressValueError, TypeError):
                continue
            if address in ipaddress.IPv4Network("100.64.0.0/10"):
                dashboard_url = f"https://{address}/"
                break
        if dashboard_url is None and isinstance(raw_dns, str) and raw_dns.isascii():
            host = raw_dns[:-1] if raw_dns.endswith(".") else raw_dns
            host = host.lower()
            labels = host.split(".")
            if (len(host) <= 253 and len(labels) >= 3 and labels[-2:] == ["ts", "net"]
                    and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                            for label in labels)):
                dashboard_url = f"https://{host}/"
        device_name = self_data.get("HostName")
        tailnet = data.get('CurrentTailnet')
        tailnet = tailnet if isinstance(tailnet, dict) else {}
        # Display-only daemon network metadata; never infer identity from Self/Peer.
        tailnet_name = None
        for candidate in (tailnet.get('Name'), tailnet.get('MagicDNSSuffix')):
            if not isinstance(candidate, str):
                continue
            name = candidate.strip().rstrip('.')
            if (0 < len(name) <= 253 and name.isprintable()
                    and '<' not in name and '>' not in name):
                tailnet_name = name
                break
        return {
            "tailnet_name": tailnet_name if state == 'Running' else None,
            "dashboard_url": dashboard_url if state == "Running" else None,
            "device_name": (device_name.strip() or None) if isinstance(device_name, str) else None,
            "available": True,
            "connected": state == "Running",
            "state": state,
            "ips": ips,
            "own_ips": own_ips,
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
