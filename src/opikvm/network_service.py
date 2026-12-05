from __future__ import annotations

import fcntl
import os
import time
from collections.abc import Callable

from .config import Settings
from .network import NetworkError, NetworkManager

class NetworkWatchdog:
    """Preserve working LAN, try saved profiles once, then keep recovery stable."""

    def __init__(self, manager: NetworkManager, recovery_timeout: int = 60,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.manager = manager
        self.recovery_timeout = recovery_timeout
        self.clock = clock
        self.disconnected_since: float | None = None
        self.pending: list[str] | None = None

    def tick(self) -> None:
        now = self.clock()
        try:
            status = self.manager.status()
            if status.get("mode") == "setup":
                self.disconnected_since = None
                self.pending = None
                return
            if self.manager.lan_ready(status):
                self.disconnected_since = None
                self.pending = None
                return
            if self.disconnected_since is None:
                self.disconnected_since = now
            if str(status.get('state', '')).startswith('connecting'):
                if self.clock() - self.disconnected_since < self.recovery_timeout - 20:
                    return
                self.pending = []
            if self.pending is None:
                self.pending = self.manager.saved_clients()
            remaining = self.recovery_timeout - (self.clock() - self.disconnected_since)
            # Reserve enough time to bring the AP up before the deadline.
            if self.pending and remaining > 20:
                profile = self.pending.pop(0)
                try:
                    self.manager.activate_client(profile, timeout=min(15, int(remaining - 15)))
                    if self.manager.lan_ready(self.manager.status()):
                        self.pending = None
                        self.disconnected_since = None
                except NetworkError:
                    pass
                return
            self.manager.activate_setup(timeout=15)
            self.disconnected_since = None
            self.pending = None
        except NetworkError:
            if self.disconnected_since is None:
                self.disconnected_since = now
            if self.clock() - self.disconnected_since >= self.recovery_timeout - 15:
                try:
                    self.manager.activate_setup(timeout=15)
                except NetworkError:
                    pass


def main() -> None:
    settings = Settings()
    manager = NetworkManager(
        interface=settings.wifi_interface,
        setup_profile=settings.setup_profile,
        setup_ssid=settings.setup_ssid,
        setup_password=settings.setup_password,
        setup_address=settings.setup_address,
    )
    # Root-owned lock is shared with explicit helper network transactions.
    fd = os.open("/run/opikvm-network.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    watchdog = NetworkWatchdog(manager, settings.network_recovery_timeout)
    profile_ready = False
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            time.sleep(2)
            continue
        try:
            if not profile_ready:
                manager.ensure_setup_profile()
                profile_ready = True
            watchdog.tick()
        except NetworkError:
            pass
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
        time.sleep(2)


if __name__ == "__main__":
    main()
