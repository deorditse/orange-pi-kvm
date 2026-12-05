from __future__ import annotations

import json
import sys
import os
import grp

from .config import Settings
from .state import ApplianceStateStore
from .provisioning import BootstrapStore


def main() -> None:
    if os.geteuid() != 0:
        raise SystemExit('Local root authorization required')
    store = ApplianceStateStore(Settings().state_path)
    if sys.argv[1:] == ['bootstrap']:
        if not sys.stdout.isatty():
            raise SystemExit('Bootstrap issuance requires a local interactive console; output must not be logged')
        if store.load().onboarding_complete:
            raise SystemExit('Onboarding is already complete')
        token = BootstrapStore(store.path.parent / 'bootstrap.json').issue()
        print(token)
        return
    payload = json.load(sys.stdin)
    store.complete_onboarding(
        str(payload["username"]),
        str(payload["password"]),
        str(payload["hostname"]),
    )
    os.chown(store.path, 0, grp.getgrnam('opikvm').gr_gid)
    os.chmod(store.path, 0o640)


if __name__ == "__main__":
    main()
