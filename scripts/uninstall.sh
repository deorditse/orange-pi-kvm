#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo: sudo ./scripts/uninstall.sh' >&2; exit 1; }
units=(opikvm-tailscale opikvm opikvm-video opikvm-network opikvm-gadget)
systemctl disable --now "${units[@]/%/.service}" 2>/dev/null || true
for unit in "${units[@]}"; do rm -f "/etc/systemd/system/$unit.service"; done
rm -f /etc/udev/rules.d/80-opikvm-hid.rules /etc/sudoers.d/opikvm /usr/local/sbin/opikvm-helper
rm -f /etc/nginx/sites-enabled/opikvm /etc/nginx/sites-available/opikvm
rm -f /etc/opikvm.env
rm -rf /etc/opikvm /opt/orange-pi-kvm
nmcli connection delete opikvm-setup >/dev/null 2>&1 || true
nmcli connection delete opikvm-client >/dev/null 2>&1 || true
systemctl daemon-reload
systemctl restart nginx.service 2>/dev/null || true
echo 'Orange Pi KVM removed. Tailscale package/account and unrelated network profiles were preserved.'
