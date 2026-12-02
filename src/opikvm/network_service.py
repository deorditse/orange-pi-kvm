from __future__ import annotations

import time

from .config import Settings
from .network import NetworkError, NetworkManager
from .state import ApplianceStateStore, StateError


def main() -> None:
    settings = Settings()
    manager = NetworkManager(
        interface=settings.wifi_interface,
        setup_profile=settings.setup_profile,
        setup_ssid=settings.setup_ssid,
        setup_password=settings.setup_password,
        setup_address=settings.setup_address,
    )
    manager.ensure_setup_profile()
    state_store = ApplianceStateStore(settings.state_path)
    disconnected_since: float | None = None
    last_client_retry = 0.0
    while True:
        try:
            try:
                onboarding_complete = state_store.load().onboarding_complete
            except StateError:
                onboarding_complete = False
            if not onboarding_complete:
                if manager.status().get("mode") != "setup":
                    manager.activate_setup()
                disconnected_since = None
                time.sleep(5)
                continue
            status = manager.status()
            if status.get("mode") == "client" and manager.connectivity() == "full":
                disconnected_since = None
            else:
                now = time.monotonic()
                if now - last_client_retry >= 30:
                    last_client_retry = now
                    try:
                        manager.activate_client()
                        if manager.connectivity() == "full":
                            disconnected_since = None
                            time.sleep(5)
                            continue
                    except NetworkError:
                        pass
                    manager.activate_setup()
                disconnected_since = disconnected_since or time.monotonic()
                if time.monotonic() - disconnected_since >= settings.network_recovery_timeout:
                    manager.activate_setup()
                    disconnected_since = None
        except NetworkError:
            disconnected_since = disconnected_since or time.monotonic()
            if time.monotonic() - disconnected_since >= settings.network_recovery_timeout:
                try:
                    manager.activate_setup()
                    disconnected_since = None
                except NetworkError:
                    pass
        time.sleep(5)


if __name__ == "__main__":
    main()
