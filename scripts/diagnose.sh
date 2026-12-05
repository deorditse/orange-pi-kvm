#!/usr/bin/env bash
set -u

echo '== Board =='; sed -n '1,6p' /etc/os-release 2>/dev/null; uname -a
echo; echo '== NetworkManager =='; nmcli general status 2>/dev/null || true; nmcli device status 2>/dev/null || true
echo; echo '== Addresses =='; ip -br addr 2>/dev/null || true
echo; echo '== USB Device Controllers =='
if compgen -G '/sys/class/udc/*' >/dev/null; then for f in /sys/class/udc/*/state; do printf '%s: %s\n' "$(basename "$(dirname "$f")")" "$(cat "$f")"; done; else echo 'No UDC found'; fi
echo; echo '== HID gadget nodes =='; ls -l /dev/hidg* 2>/dev/null || echo 'No /dev/hidg* nodes found'
echo; echo '== Video devices =='; v4l2-ctl --list-devices 2>/dev/null || true
if capture=$("$(dirname "$0")/find_capture.sh" 2>/dev/null); then echo "Selected USB capture: $capture"; else echo 'Selected USB capture: none'; fi
echo; echo '== Tailscale =='; tailscale status --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print({"BackendState":d.get("BackendState"),"TailscaleIPs":d.get("TailscaleIPs"),"DNSName":(d.get("Self") or {}).get("DNSName")})' 2>/dev/null || echo 'Tailscale unavailable or logged out'
echo; echo '== Services =='
for unit in opikvm-gadget opikvm-network opikvm-video opikvm opikvm-tailscale opikvm-update opikvm-update-recover tailscaled nginx; do
  printf '%s: ' "$unit"
  systemctl is-active "$unit.service" 2>/dev/null || true
done
echo 'Raw logs and process command lines are intentionally excluded; inspect them locally before sharing.'
