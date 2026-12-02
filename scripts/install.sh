#!/usr/bin/env bash
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo 'Run with sudo: sudo ./scripts/install.sh' >&2; exit 1; }
SOURCE_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
INSTALL_DIR=/opt/orange-pi-kvm
ENV_FILE=/etc/opikvm.env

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
DEBIAN_FRONTEND=noninteractive apt-get install -y python3 python3-venv ffmpeg v4l-utils network-manager nginx curl ca-certificates sudo openssl
if ! command -v tailscale >/dev/null 2>&1; then
  if [[ -n ${TAILSCALE_DEB:-} && -r ${TAILSCALE_DEB} ]]; then
    dpkg -i "$TAILSCALE_DEB" || apt-get install -f -y
  else
    curl -fsSL --connect-timeout 15 --max-time 90 https://tailscale.com/install.sh | sh
  fi
fi
systemctl enable --now NetworkManager.service tailscaled.service nginx.service
nmcli -t -f DEVICE,TYPE device status | grep -q ':wifi$' || { echo 'NetworkManager does not own a Wi-Fi device.' >&2; exit 1; }

getent group opikvm >/dev/null || groupadd --system opikvm
if ! id opikvm >/dev/null 2>&1; then
  useradd --system --gid opikvm --groups video --home-dir /var/lib/opikvm --shell /usr/sbin/nologin opikvm
else
  usermod -a -G video opikvm
fi
install -d -o opikvm -g opikvm -m 0750 /var/lib/opikvm
install -d -o root -g opikvm -m 0750 /etc/opikvm
if [[ ! -s /etc/opikvm/tls.key || ! -s /etc/opikvm/tls.crt ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj '/CN=OrangePi-KVM' -keyout /etc/opikvm/tls.key -out /etc/opikvm/tls.crt >/dev/null 2>&1
fi
chown root:root /etc/opikvm/tls.key /etc/opikvm/tls.crt
chmod 0600 /etc/opikvm/tls.key
chmod 0644 /etc/opikvm/tls.crt

rm -rf "$INSTALL_DIR"
install -d -m 0755 "$INSTALL_DIR"
cp -a "$SOURCE_DIR/src" "$SOURCE_DIR/web" "$SOURCE_DIR/scripts" "$SOURCE_DIR/requirements.txt" "$INSTALL_DIR/"
chown -R root:root "$INSTALL_DIR"
find "$INSTALL_DIR" -type d -exec chmod 0755 {} +
find "$INSTALL_DIR" -type f -exec chmod 0644 {} +
chmod 0755 "$INSTALL_DIR/scripts/"*.sh
python3 -m venv "$INSTALL_DIR/.venv"
"$INSTALL_DIR/.venv/bin/pip" install --no-cache-dir --upgrade pip
"$INSTALL_DIR/.venv/bin/pip" install --no-cache-dir -r "$INSTALL_DIR/requirements.txt"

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
chown root:opikvm "$ENV_FILE"; chmod 0640 "$ENV_FILE"

env KVM_STATE_PATH=/etc/opikvm/state.json PYTHONPATH="$INSTALL_DIR/src" "$INSTALL_DIR/.venv/bin/python" - <<'PY'
from opikvm.state import ApplianceStateStore
ApplianceStateStore('/etc/opikvm/state.json').ensure()
PY
chown root:opikvm /etc/opikvm/state.json; chmod 0640 /etc/opikvm/state.json

install -m 0750 "$SOURCE_DIR/scripts/opikvm-helper.sh" /usr/local/sbin/opikvm-helper
chown root:root /usr/local/sbin/opikvm-helper
cat >/etc/sudoers.d/opikvm <<'EOF'
opikvm ALL=(root) NOPASSWD: /usr/local/sbin/opikvm-helper *
EOF
chmod 0440 /etc/sudoers.d/opikvm
visudo -cf /etc/sudoers.d/opikvm

for unit in opikvm-gadget opikvm-network opikvm-video opikvm opikvm-tailscale; do
  install -m 0644 "$SOURCE_DIR/systemd/$unit.service" "/etc/systemd/system/$unit.service"
done
install -m 0644 "$SOURCE_DIR/systemd/opikvm-nginx.conf" /etc/nginx/sites-available/opikvm
ln -sfn /etc/nginx/sites-available/opikvm /etc/nginx/sites-enabled/opikvm
rm -f /etc/nginx/sites-enabled/default
nginx -t

cat >/etc/udev/rules.d/80-opikvm-hid.rules <<'EOF'
KERNEL=="hidg[0-9]*", GROUP="opikvm", MODE="0660"
EOF

systemctl daemon-reload
systemctl enable opikvm-gadget.service opikvm-network.service opikvm-video.service opikvm.service opikvm-tailscale.service
systemctl restart nginx.service

echo
echo 'Installation complete. Reboot when ready:'
echo '  sudo reboot'
echo 'First setup (available within 90 seconds when normal Wi-Fi is unavailable):'
echo '  SSID: OrangePi-KVM-Setup'
echo '  Wi-Fi password: 12345678'
echo '  URL: http://192.168.4.1/'
echo '  Panel login/password: 123 / 123 (must be changed during setup)'
echo 'No Tailscale key was installed and no public port was configured.'
