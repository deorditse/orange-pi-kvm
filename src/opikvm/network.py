from __future__ import annotations

import ipaddress
import os
import re
import shlex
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

    def _run(self, args: list[str], *, secret: bool = False, input_text: str | None = None, timeout: int = 5,
             strip_output: bool = True) -> str:
        try:
            result = self.runner(args, check=True, capture_output=True, text=True, timeout=timeout, input=input_text,
                                 env={**os.environ, 'LC_ALL': 'C'})
        except (OSError, subprocess.SubprocessError) as exc:
            message = "NetworkManager operation failed" if secret else f"NetworkManager operation failed: {exc}"
            raise NetworkError(message) from exc
        return result.stdout.strip() if strip_output else result.stdout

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

    def local_discovery(self) -> dict[str, object]:
        result: dict[str, object] = {'mdns_name': None, 'management_url': None}
        try:
            observed = shlex.split(self._run([
                'busctl', '--system', '--timeout=1s', 'call', 'org.freedesktop.Avahi', '/',
                'org.freedesktop.Avahi.Server', 'GetHostNameFqdn'], timeout=1))
            if len(observed) != 2 or observed[0] != 's':
                return result
            name = observed[1]
            if name.endswith('.'):
                name = name[:-1]
            labels = name.split('.')
            if (len(name) > 253 or len(labels) < 2 or labels[-1].lower() != 'local'
                    or not all(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?',
                                            label) for label in labels)):
                return result
            result.update(mdns_name=name, management_url='https://' + name + '/')
        except (NetworkError, ValueError):
            # Discovery is metadata, not evidence that a working LAN has failed.
            pass
        return result

    def status(self) -> dict[str, object]:
        output = self._run(["nmcli", "-t", "--escape", "yes", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"])
        for line in output.splitlines():
            fields = _split_terse(line)
            if len(fields) >= 4 and fields[1] == "wifi":
                connection = fields[3]
                ssid = None
                wifi_mode = None
                addresses: list[str] = []
                discovery: dict[str, object] = {'mdns_name': None, 'management_url': None}
                if fields[2] == 'connected':
                    try:
                        details = self._run(['nmcli', '--escape', 'no', '-g',
                                             '802-11-wireless.ssid,802-11-wireless.mode',
                                             'connection', 'show', 'id', connection], timeout=1,
                                            strip_output=False)
                        # nmcli frames fields with LF; SSIDs may contain LF or
                        # Unicode line separators, so isolate the final mode.
                        if details.endswith('\n'):
                            details = details[:-1]
                        if '\n' in details:
                            observed_ssid, observed_mode = details.rsplit('\n', 1)
                            ssid = observed_ssid or None
                            wifi_mode = observed_mode or None
                    except NetworkError:
                        pass
                    try:
                        values = self._run(['nmcli', '--escape', 'no', '-g', 'IP4.ADDRESS,IP6.ADDRESS',
                                            'device', 'show', fields[0]], timeout=1)
                        for value in values.splitlines()[:32]:
                            try:
                                address = str(ipaddress.ip_interface(value))
                            except ValueError:
                                continue
                            if address not in addresses:
                                addresses.append(address)
                    except NetworkError:
                        pass
                    discovery = self.local_discovery()
                return {
                    **discovery,
                    "ssid": ssid, "addresses": addresses, "wifi_mode": wifi_mode,
                    "interface": fields[0],
                    "state": fields[2],
                    "connection": connection,
                    "mode": "setup" if connection == self.setup_profile else "client" if re.fullmatch(r'opikvm-client(?:-[a-f0-9]{32})?', connection) and fields[2] == "connected" else "other" if fields[2] == "connected" else "disconnected",
                }
        return {"interface": self.interface or None, "state": "unavailable", "connection": None,
                "mode": "unavailable", "ssid": None, "addresses": [], "wifi_mode": None,
                "mdns_name": None, "management_url": None}

    def login_path(self, peer: str):
        """Read-only first-claim reachability, independent of watchdog budgets.

        A private source alone is not evidence: require a connected physical
        NetworkManager interface, a matching observed CIDR and a direct route.
        Never consider tunnel/bridge devices or routed tailnet peers local.
        """
        import json
        try:
            address = ipaddress.ip_address(peer)
            local_ranges = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7')
            if not any(address in ipaddress.ip_network(cidr) for cidr in local_ranges):
                return None
            devices = self._run(['nmcli', '-t', '--escape', 'yes', '-f',
                                 'DEVICE,TYPE,STATE,CONNECTION', 'device', 'status'])
            for line in devices.splitlines()[:32]:
                fields = _split_terse(line)
                if len(fields) != 4:
                    continue
                interface, kind, state, profile = fields
                if kind not in {'wifi', 'ethernet'} or state != 'connected':
                    continue
                setup = kind == 'wifi' and profile == self.setup_profile
                if kind == 'wifi':
                    mode = self._run(['nmcli', '-g', '802-11-wireless.mode', 'connection', 'show', 'id', profile])
                    if mode not in ({'ap'} if setup else {'infrastructure', ''}):
                        continue
                values = self._run(['nmcli', '-g', 'IP4.ADDRESS,IP6.ADDRESS', 'device', 'show', interface])
                for value in values.splitlines()[:32]:
                    observed = ipaddress.ip_interface(value)
                    if address not in observed.network or address == observed.ip:
                        continue
                    if setup and (str(observed) != self.setup_address or address.version != 4):
                        continue
                    routes = json.loads(self._run(['ip', '-j', 'route', 'get', str(address)]))
                    if (len(routes) == 1 and routes[0].get('dev') == interface
                            and not routes[0].get('gateway')):
                        return ('ap:' if setup else 'lan:') + interface
        except (ValueError, TypeError, KeyError, NetworkError):
            return None
        return None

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

    def lan_ready(self, status: dict[str, object] | None = None) -> bool:
        status = status if status is not None else self.status()
        if status.get('state') != 'connected' or status.get('mode') not in {'client', 'other'}:
            return False
        if 'addresses' in status and 'wifi_mode' in status:
            mode = status['wifi_mode']
            addresses = status['addresses']
        else:
            profile = str(status.get('connection') or '')
            interface = str(status.get('interface') or '')
            mode = self._run(['nmcli', '-g', '802-11-wireless.mode', 'connection', 'show', 'id', profile])
            if mode not in {'infrastructure', ''}:
                return False
            addresses = self._run(['nmcli', '--escape', 'no', '-g', 'IP4.ADDRESS,IP6.ADDRESS',
                                   'device', 'show', interface]).splitlines()
        if mode not in {'infrastructure', ''} or not isinstance(addresses, list):
            return False
        for value in addresses[:32]:
            if not isinstance(value, str):
                continue
            try:
                address = ipaddress.ip_interface(value).ip
            except ValueError:
                continue
            if not (address.is_link_local or address.is_loopback or address.is_unspecified
                    or address.is_multicast or str(address) == '255.255.255.255'):
                return True
        return False

    def saved_clients(self) -> list[str]:
        output = self._run(['nmcli', '-t', '--escape', 'yes', '-f', 'UUID,TYPE,NAME', 'connection', 'show'])
        profiles: list[str] = []
        inspected = 0
        # Bound enumeration so a large profile database cannot defeat recovery.
        for line in output.splitlines():
            fields = _split_terse(line)
            if len(fields) != 3 or fields[1] != '802-11-wireless' or fields[2] == self.setup_profile:
                continue
            inspected += 1
            mode = self._run(['nmcli', '-g', '802-11-wireless.mode', 'connection', 'show', 'uuid', fields[0]], timeout=2)
            if mode in {'infrastructure', ''}:
                profiles.append(fields[0])
            if len(profiles) >= 3 or inspected >= 6:
                break
        return profiles

    def activate_setup(self, timeout: int = 15) -> None:
        self._run(["nmcli", '--wait', str(max(1, timeout - 1)), "connection", "up", 'id', self.setup_profile], timeout=timeout)

    def activate_client(self, profile: str | None = None, timeout: int = 15) -> None:
        selector = ['uuid', profile] if profile else ['id', 'opikvm-client']
        self._run(["nmcli", '--wait', str(max(1, timeout - 1)), "connection", "up", *selector], timeout=timeout)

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
        output = self._run(['nmcli', '-t', '--escape', 'yes', '-f', 'UUID,NAME', 'connection', 'show'])
        for line in output.splitlines():
            fields = _split_terse(line)
            if len(fields) == 2 and re.fullmatch(r'opikvm-client(?:-[a-f0-9]{32})?', fields[1]):
                self._run(['nmcli', 'connection', 'delete', 'uuid', fields[0]])

    def connectivity(self) -> str:
        return self._run(["nmcli", "-t", "-f", "CONNECTIVITY", "general"])
