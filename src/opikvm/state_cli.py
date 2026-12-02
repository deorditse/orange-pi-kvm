from __future__ import annotations

import json
import sys

from .config import Settings
from .state import ApplianceStateStore


def main() -> None:
    payload = json.load(sys.stdin)
    store = ApplianceStateStore(Settings().state_path)
    store.complete_onboarding(
        str(payload["username"]),
        str(payload["password"]),
        str(payload["hostname"]),
    )


if __name__ == "__main__":
    main()
