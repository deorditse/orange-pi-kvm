#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo' >&2; exit 1; }
cd /
export PYTHONNOUSERSITE=1
env PYTHONPATH=/opt/orange-pi-kvm/src /opt/orange-pi-kvm/.venv/bin/python - <<'PY'
import fcntl
import grp
import os
from pathlib import Path
from opikvm.network import NetworkManager
from opikvm.state import ApplianceStateStore

fd = os.open('/run/opikvm-network.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX)
manager = NetworkManager()
manager.forget_project_client()
store = ApplianceStateStore('/etc/opikvm/state.json')
store.reset_onboarding()
os.chown(store.path, 0, grp.getgrnam('opikvm').gr_gid)
os.chmod(store.path, 0o640)
Path('/etc/opikvm/bootstrap.json').unlink(missing_ok=True)
manager.ensure_setup_profile()
manager.activate_setup()
os.close(fd)
PY
systemctl enable --now opikvm-network.service
echo 'Setup mode enabled: SSID OrangePi-KVM-Setup, http://192.168.4.1/'
