#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo' >&2; exit 1; }
nmcli connection delete opikvm-client >/dev/null 2>&1 || true
rm -f /etc/opikvm/state.json
systemctl restart opikvm-network.service
/opt/orange-pi-kvm/scripts/opikvm-helper.sh setup-mode
echo 'Setup mode enabled: SSID OrangePi-KVM-Setup, http://192.168.4.1/'
