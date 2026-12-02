from __future__ import annotations

import subprocess
from collections.abc import Callable


class NetworkError(RuntimeError):
    pass


def _split_terse(line: str) -> list[str]:
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    current.append("\\") if escaped else None
    fields.append("".join(current))
    return fields


class NetworkManager:
    def __init__(
        self,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        interface: str = "",
        setup_profile: str = "opikvm-setup",
        setup_ssid: str = "OrangePi-KVM-Setup",
        setup_password: str = "12345678",
        setup_address: str = "192.168.4.1/24",
    ) -> None:
        self.runner = runner
        self.interface = interface
        self.setup_profile = setup_profile
        self.setup_ssid = setup_ssid
        self.setup_password = setup_password
        self.setup_address = setup_address

    def _run(self, args: list[str], *, secret: bool = False, input_text: str | None = None) -> str:
        try:
            result = self.runner(args, check=True, capture_output=True, text=True, timeout=45, input=input_text)
        except (OSError, subprocess.SubprocessError) as exc:
            message = "NetworkManager operation failed" if secret else f"NetworkManager operation failed: {exc}"
            raise NetworkError(message) from exc
        return result.stdout.strip()

    def wifi_interface(self) -> str:
        if self.interface:
            return self.interface
        output = self._run(["nmcli", "-t", "-f", "DEVICE,TYPE", "device", "status"])
        for line in output.splitlines():
            fields = _split_terse(line)
            if len(fields) >= 2 and fields[1] == "wifi":
                return fields[0]
        raise NetworkError("No NetworkManager Wi-Fi device found")

    def scan(self) -> list[dict[str, object]]:
        interface = self.wifi_interface() if self.interface else None
        args = ["nmcli", "-t", "--escape", "yes", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list"]
        if interface:
            args += ["ifname", interface]
        output = self._run(args)
        networks: dict[str, dict[str, object]] = {}
        for line in output.splitlines():
            fields = _split_terse(line)
            if len(fields) < 3 or not fields[0]:
                continue
            signal = int(fields[1] or 0)
            item: dict[str, object] = {"ssid": fields[0], "signal": signal, "security": fields[2] or "open"}
            previous_signal = networks.get(fields[0], {}).get("signal", -1)
            if fields[0] not in networks or signal > (previous_signal if isinstance(previous_signal, int) else -1):
                networks[fields[0]] = item
        def signal_value(item: dict[str, object]) -> int:
            value = item.get("signal")
            return value if isinstance(value, int) else -1

        return sorted(networks.values(), key=signal_value, reverse=True)

    def status(self) -> dict[str, object]:
        output = self._run(["nmcli", "-t", "--escape", "yes", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"])
        for line in output.splitlines():
            fields = _split_terse(line)
            if len(fields) >= 4 and fields[1] == "wifi":
                connection = fields[3]
                return {
                    "interface": fields[0],
                    "state": fields[2],
                    "connection": connection,
                    "mode": "setup" if connection == self.setup_profile else "client" if connection == "opikvm-client" and fields[2] == "connected" else "other" if fields[2] == "connected" else "disconnected",
                }
        return {"interface": self.interface or None, "state": "unavailable", "connection": None, "mode": "unavailable"}

    def ensure_setup_profile(self) -> None:
        interface = self.wifi_interface()
        profiles = self._run(["nmcli", "-t", "-f", "NAME", "connection", "show"]).splitlines()
        action = "modify" if self.setup_profile in profiles else "add"
        prefix = ["nmcli", "connection", action]
        if action == "add":
            prefix += ["type", "wifi", "ifname", interface, "con-name", self.setup_profile]
        else:
            prefix += [self.setup_profile, "connection.interface-name", interface]
        self._run(prefix + [
            "802-11-wireless.ssid", self.setup_ssid,
            "ipv4.method", "shared", "ipv4.addresses", self.setup_address,
            "ipv6.method", "disabled", "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
            "802-11-wireless-security.key-mgmt", "wpa-psk", "802-11-wireless-security.psk", self.setup_password,
            "802-11-wireless-security.proto", "rsn",
            "802-11-wireless-security.pairwise", "ccmp",
            "802-11-wireless-security.group", "ccmp",
            "connection.autoconnect", "no",
        ], secret=True)

    def activate_setup(self) -> None:
        self._run(["nmcli", "connection", "up", self.setup_profile])

    def activate_client(self) -> None:
        self._run(["nmcli", "connection", "up", "opikvm-client"])

    def connect(self, ssid: str, password: str) -> None:
        if not ssid or len(ssid.encode("utf-8")) > 32:
            raise NetworkError("SSID is invalid")
        if password and len(password) < 8:
            raise NetworkError("Wi-Fi password is invalid")
        args = ["nmcli", "--ask", "device", "wifi", "connect", ssid]
        if self.interface:
            args += ["ifname", self.interface]
        self._run(args, secret=True, input_text=f"{password}\n" if password else None)

    def forget_project_client(self) -> None:
        try:
            self._run(["nmcli", "connection", "delete", "opikvm-client"])
        except NetworkError:
            pass

    def connectivity(self) -> str:
        return self._run(["nmcli", "-t", "-f", "CONNECTIVITY", "general"])
