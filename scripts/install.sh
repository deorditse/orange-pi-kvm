#!/usr/bin/env bash
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo 'Run with sudo: sudo ./scripts/install.sh' >&2; exit 1; }
SOURCE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd /
RELEASES_DIR=/opt/opikvm-releases
ENV_FILE=/etc/opikvm.env
umask 0027
# Fail before package/platform changes if this is not an exact committed tree.
# Deploy only a reviewed commit; uncommitted local changes are never labeled HEAD.
python3 -I "$SOURCE_DIR/scripts/install_runtime.py" revision "$SOURCE_DIR" >/dev/null
[[ ! -e /var/lib/opikvm-update/installer-transaction.json ]] || {
  echo 'An installer rollback is pending; run sudo python3 -I scripts/install_runtime.py recover from this reviewed checkout.' >&2
  exit 1
}
[[ ! -e /var/lib/opikvm-update/transaction.json ]] || {
  echo 'An update recovery is pending; run sudo /usr/local/sbin/opikvm-update --recover first.' >&2
  exit 1
}

kernel=$(uname -r | cut -d- -f1)
if [[ $(printf '6.1\n%s\n' "$kernel" | sort -V | head -n1) != 6.1 ]]; then
  echo "Linux 6.1+ required; found $kernel" >&2
  exit 1
fi

[[ -r /etc/debian_version ]] || { echo 'Debian/Armbian is required.' >&2; exit 1; }
modprobe libcomposite 2>/dev/null || { echo 'Kernel module libcomposite is unavailable.' >&2; exit 1; }
mountpoint -q /sys/kernel/config || mount -t configfs configfs /sys/kernel/config
compgen -G '/sys/class/udc/*' >/dev/null || { echo 'No USB Device Controller found; enable USB0 device mode before installation.' >&2; exit 1; }
wifi_found=0
for wireless in /sys/class/net/*/wireless; do [[ -d $wireless ]] && wifi_found=1; done
(( wifi_found == 1 )) || { echo 'No Wi-Fi interface found.' >&2; exit 1; }
if ! systemctl is-active --quiet NetworkManager.service; then
  if systemctl is-active --quiet systemd-networkd.service || systemctl is-active --quiet networking.service; then
    echo 'Another network manager is active. Migrate Wi-Fi to NetworkManager before installation.' >&2
    exit 1
  fi
fi
if command -v nmcli >/dev/null 2>&1; then
  nmcli -t -f DEVICE,TYPE device status | grep -q ':wifi$' || { echo 'NetworkManager does not own the Wi-Fi device.' >&2; exit 1; }
fi

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get --no-upgrade install -y python3 python3-venv ffmpeg v4l-utils network-manager nginx curl ca-certificates sudo openssl git openssh-server
if ! command -v tailscale >/dev/null 2>&1; then
  if [[ -n ${TAILSCALE_DEB:-} && -r ${TAILSCALE_DEB} ]]; then
    dpkg -i "$TAILSCALE_DEB" || apt-get --no-upgrade install -f -y
  else
    curl -fsSL --connect-timeout 15 --max-time 90 https://tailscale.com/install.sh | sh
  fi
fi
systemctl enable --now NetworkManager.service tailscaled.service nginx.service
systemctl enable --now ssh
nmcli -t -f DEVICE,TYPE device status | grep -q ':wifi$' || { echo 'NetworkManager does not own a Wi-Fi device.' >&2; exit 1; }

getent group opikvm >/dev/null || groupadd --system opikvm
if ! id opikvm >/dev/null 2>&1; then
  useradd --system --gid opikvm --groups video --home-dir /var/lib/opikvm --shell /usr/sbin/nologin opikvm
else
  usermod -a -G video opikvm
fi
install -d -o opikvm -g opikvm -m 0750 /var/lib/opikvm
install -d -o root -g opikvm -m 0750 /etc/opikvm
install -d -o root -g root -m 0755 "$RELEASES_DIR"
# git archive only tracked HEAD, and create venv at its FINAL SHA path.
INSTALL_DIR=$(python3 -I "$SOURCE_DIR/scripts/install_runtime.py" stage "$SOURCE_DIR")
chown -R root:root "$INSTALL_DIR"

# Never replace one half of an existing TLS identity with a newly generated pair.
if [[ ! -e /etc/opikvm/tls.key && ! -e /etc/opikvm/tls.crt ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj '/CN=OrangePi-KVM' -keyout /etc/opikvm/tls.key -out /etc/opikvm/tls.crt >/dev/null 2>&1
elif [[ ! -s /etc/opikvm/tls.key || ! -s /etc/opikvm/tls.crt ]]; then
  echo 'Incomplete TLS identity; restore the existing key/certificate pair before installing.' >&2
  exit 1
fi
chown root:root /etc/opikvm/tls.key /etc/opikvm/tls.crt
chmod 0600 /etc/opikvm/tls.key
chmod 0644 /etc/opikvm/tls.crt

# Prefer the migrated runtime file; never overwrite it on a repeated install.
if [[ -f /etc/opikvm/runtime.env ]]; then
  ENV_FILE=/etc/opikvm/runtime.env
elif [[ -L "$ENV_FILE" ]]; then
  echo 'Environment symlink has no runtime file; repair it before installing.' >&2
  exit 1
fi
if [[ ! -e "$ENV_FILE" ]]; then
cat >"$ENV_FILE" <<'EOF'
KVM_HOST=127.0.0.1
KVM_PORT=8000
KVM_STATE_PATH=/etc/opikvm/state.json
KVM_HELPER_PATH=/usr/local/sbin/opikvm-helper
KVM_KEYBOARD_DEVICE=/dev/hidg0
KVM_MOUSE_DEVICE=/dev/hidg1
KVM_VIDEO_DEVICE=auto
KVM_VIDEO_SIZE=1280x720
KVM_VIDEO_FPS=30
KVM_VIDEO_QUALITY=5
KVM_VIDEO_INPUT_FORMAT=mjpeg
KVM_VIDEO_COPY=1
KVM_SETUP_SSID=OrangePi-KVM-Setup
KVM_SETUP_PASSWORD=12345678
KVM_SETUP_ADDRESS=192.168.4.1/24
KVM_SETUP_PROFILE=opikvm-setup
KVM_NETWORK_RECOVERY_TIMEOUT=60
EOF
fi
chown root:opikvm "$ENV_FILE"; chmod 0640 "$ENV_FILE"

env KVM_STATE_PATH=/etc/opikvm/state.json PYTHONPATH="$INSTALL_DIR/src" "$INSTALL_DIR/.venv/bin/python" - <<'PY'
from opikvm.state import ApplianceStateStore
ApplianceStateStore('/etc/opikvm/state.json').ensure()
PY
chown root:opikvm /etc/opikvm/state.json; chmod 0640 /etc/opikvm/state.json

# Root-owned stable updater, platform backups, env alias migration, atomic live
# switch and runtime health finalization are one rollback-capable transaction.
python3 -I "$SOURCE_DIR/scripts/install_runtime.py" activate "$INSTALL_DIR"

echo
echo 'Installation complete and runtime health finalized. Current Wi-Fi and SSH were preserved.'
echo 'No reboot or Wi-Fi/HID reset was performed.'
echo 'First setup (available within 90 seconds when normal Wi-Fi is unavailable):'
echo '  SSID: OrangePi-KVM-Setup'
echo '  Wi-Fi password: 12345678'
echo '  URL: http://192.168.4.1/'
echo '  Initial panel login/password: 123 / 123 (existing credentials were preserved)'
echo 'No Tailscale key was installed and no public port was configured.'
