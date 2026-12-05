#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo 'Run with sudo: sudo ./scripts/uninstall.sh' >&2; exit 1; }
cd /
export PYTHONNOUSERSITE=1
# Stop connection-triggered updates before touching the running release.
rm -f /etc/NetworkManager/dispatcher.d/90-opikvm-update
units=(opikvm-update opikvm-update-recover opikvm-tailscale opikvm opikvm-video opikvm-network opikvm-gadget)
systemctl disable --now "${units[@]/%/.service}" 2>/dev/null || true
systemctl stop 'opikvm-network-*.timer' 'opikvm-network-*.service' 2>/dev/null || true
if [[ -x /opt/orange-pi-kvm/.venv/bin/python ]]; then
  env PYTHONPATH=/opt/orange-pi-kvm/src /opt/orange-pi-kvm/.venv/bin/python -c 'from opikvm.network import NetworkManager; NetworkManager().forget_project_client()' || true
fi
if [[ -f /sys/kernel/config/usb_gadget/opikvm/UDC ]]; then
  printf '' >/sys/kernel/config/usb_gadget/opikvm/UDC
fi
for unit in "${units[@]}"; do
  rm -f "/etc/systemd/system/$unit.service"
  rm -f "/etc/systemd/system/$unit.service.d/10-update-recovery.conf"
done
rm -f /etc/udev/rules.d/80-opikvm-hid.rules /etc/sudoers.d/opikvm /usr/local/sbin/opikvm-helper
rm -f /etc/nginx/sites-enabled/opikvm /etc/nginx/sites-available/opikvm
rm -f /etc/opikvm.env /etc/opikvm-update.json /etc/tmpfiles.d/opikvm.conf /usr/local/sbin/opikvm-update
rm -rf /etc/opikvm /opt/orange-pi-kvm /opt/opikvm-releases /var/lib/opikvm-update /usr/local/lib/opikvm-updater
nmcli connection delete opikvm-setup >/dev/null 2>&1 || true
nmcli connection delete opikvm-client >/dev/null 2>&1 || true
systemctl daemon-reload
systemctl restart nginx.service 2>/dev/null || true
echo 'Orange Pi KVM removed. Tailscale package/account and unrelated network profiles were preserved.'
