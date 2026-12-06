from __future__ import annotations

import json
import sys
import os
import grp

from .config import Settings
from .state import ApplianceStateStore, StateError
from .provisioning import BootstrapStore, Provisioner


def main() -> None:
    if os.geteuid() != 0:
        raise SystemExit('Local root authorization required')
    store = ApplianceStateStore(Settings().state_path)
    if sys.argv[1:] == ['require-configured']:
        try:
            if store.load().password_change_required:
                raise StateError('Password replacement is required')
        except StateError:
            raise SystemExit('Configured panel credentials are required') from None
        return
    if sys.argv[1:] == ['bootstrap']:
        if not sys.stdout.isatty():
            raise SystemExit('Bootstrap issuance requires a local interactive console; output must not be logged')
        if store.load().onboarding_complete:
            raise SystemExit('Onboarding is already complete')
        token = BootstrapStore(store.path.parent / 'bootstrap.json').issue()
        print(token)
        return
    payload = json.load(sys.stdin)
    # Legacy complete-state must share the same lock/proof boundary, never
    # write credentials directly from the unprivileged helper caller.
    try:
        result = Provisioner(store, gid=grp.getgrnam('opikvm').gr_gid).submit(payload)
    except (StateError, ValueError, KeyError, TypeError):
        raise SystemExit('Provisioning action failed') from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
