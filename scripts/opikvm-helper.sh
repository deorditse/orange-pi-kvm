#!/usr/bin/env bash
set -euo pipefail

SETUP_PROFILE=opikvm-setup
CLIENT_PROFILE=opikvm-client
ENV_FILE=/etc/opikvm.env

fail() { echo "$1" >&2; exit 2; }
valid_hostname() { [[ $1 =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$ ]]; }

command=${1:-}
case "$command" in
  restart)
    service=${2:-}
    case "$service" in opikvm|opikvm-video|opikvm-network|opikvm-tailscale|opikvm-gadget) ;; *) fail 'Service is not allowed' ;; esac
    systemctl restart "$service.service"
    ;;
  reboot)
    systemctl reboot
    ;;
  hostname)
    hostname=${2:-}
    valid_hostname "$hostname" || fail 'Hostname is invalid'
    hostnamectl set-hostname "$hostname"
    ;;
  complete-state)
    env PYTHONPATH=/opt/orange-pi-kvm/src KVM_STATE_PATH=/etc/opikvm/state.json /opt/orange-pi-kvm/.venv/bin/python -m opikvm.state_cli
    chown root:opikvm /etc/opikvm/state.json
    chmod 0640 /etc/opikvm/state.json
    ;;
  wifi-connect)
    ssid=${2:-}; hidden=${3:-no}; IFS= read -r password || password=
    [[ -n $ssid && ${#ssid} -le 32 ]] || fail 'SSID is invalid'
    [[ -z $password || ${#password} -ge 8 ]] || fail 'Wi-Fi password is invalid'
    nmcli connection delete "$CLIENT_PROFILE" >/dev/null 2>&1 || true
    args=(--ask device wifi connect "$ssid" name "$CLIENT_PROFILE")
    [[ $hidden == yes ]] && args+=(hidden yes)
    if ! printf '%s\n' "$password" | nmcli "${args[@]}" >/dev/null; then
      nmcli connection up "$SETUP_PROFILE" >/dev/null 2>&1 || true
      fail 'Wi-Fi connection failed; setup mode restored'
    fi
    interface=$(nmcli -t -f GENERAL.DEVICE connection show "$CLIENT_PROFILE" | cut -d: -f2-)
    nmcli -g IP4.ADDRESS,IP4.GATEWAY device show "$interface" | grep -q '[0-9]' || { nmcli connection up "$SETUP_PROFILE" >/dev/null 2>&1 || true; fail 'Wi-Fi has no usable IPv4 configuration'; }
    timeout 10 getent ahosts login.tailscale.com >/dev/null || { nmcli connection up "$SETUP_PROFILE" >/dev/null 2>&1 || true; fail 'Wi-Fi has no DNS/Internet connectivity'; }
    ;;
  setup-mode)
    nmcli connection up "$SETUP_PROFILE" >/dev/null
    ;;
  tailscale-key)
    IFS= read -r key || key=
    [[ $key == tskey-* ]] || fail 'Tailscale auth key is invalid'
    keyfile=$(mktemp /run/opikvm-tskey.XXXXXX)
    trap 'rm -f "$keyfile"' EXIT
    chmod 0600 "$keyfile"
    printf '%s' "$key" >"$keyfile"
    tailscale up --auth-key="file:$keyfile" --accept-dns=true >/dev/null
    rm -f "$keyfile"; trap - EXIT
    ;;
  tailscale-login)
    set +e
    output=$(timeout 10 tailscale up --accept-dns=true 2>&1)
    set -e
    url=$(printf '%s\n' "$output" | sed -nE 's#.*(https://login\.tailscale\.com/[^[:space:]]+).*#\1#p' | head -n1)
    [[ -n $url ]] || fail 'Tailscale did not provide an authorization URL'
    printf '%s\n' "$url"
    ;;
  tailscale-interactive)
    ssid=${2:-}; hidden=${3:-no}; IFS= read -r password || password=
    [[ -n $ssid && ${#ssid} -le 32 ]] || fail 'SSID is invalid'
    [[ -z $password || ${#password} -ge 8 ]] || fail 'Wi-Fi password is invalid'
    rm -f /run/opikvm/tailscale-login-url
    nmcli connection delete "$CLIENT_PROFILE" >/dev/null 2>&1 || true
    args=(--ask device wifi connect "$ssid" name "$CLIENT_PROFILE")
    [[ $hidden == yes ]] && args+=(hidden yes)
    if ! printf '%s\n' "$password" | nmcli "${args[@]}" >/dev/null; then
      nmcli connection up "$SETUP_PROFILE" >/dev/null 2>&1 || true
      fail 'Wi-Fi connection failed; setup mode restored'
    fi
    set +e
    output=$(timeout 15 tailscale up --accept-dns=true 2>&1)
    set -e
    url=$(printf '%s\n' "$output" | sed -nE 's#.*(https://login\.tailscale\.com/[^[:space:]]+).*#\1#p' | head -n1)
    install -d -o root -g opikvm -m 0750 /run/opikvm
    if [[ -n $url ]]; then printf '%s\n' "$url" >/run/opikvm/tailscale-login-url; chown root:opikvm /run/opikvm/tailscale-login-url; chmod 0640 /run/opikvm/tailscale-login-url; fi
    nmcli connection up "$SETUP_PROFILE" >/dev/null 2>&1 || true
    [[ -n $url ]] || fail 'Tailscale did not provide an authorization URL'
    ;;
  tailscale-login-url)
    [[ -r /run/opikvm/tailscale-login-url ]] || fail 'Authorization URL is not ready'
    cat /run/opikvm/tailscale-login-url
    ;;
  video)
    size=${2:-}; fps=${3:-}; quality=${4:-}
    case "$size" in 640x480|1280x720|1920x1080) ;; *) fail 'Video size is invalid' ;; esac
    case "$fps" in 10|15|20|25|30|60) ;; *) fail 'Video FPS is invalid' ;; esac
    [[ $quality =~ ^[0-9]+$ ]] && (( quality >= 2 && quality <= 31 )) || fail 'Video quality is invalid'
    tmp=$(mktemp /etc/opikvm.env.XXXXXX)
    trap 'rm -f "$tmp"' EXIT
    awk '!/^KVM_VIDEO_(SIZE|FPS|QUALITY)=/' "$ENV_FILE" >"$tmp"
    printf 'KVM_VIDEO_SIZE=%s\nKVM_VIDEO_FPS=%s\nKVM_VIDEO_QUALITY=%s\n' "$size" "$fps" "$quality" >>"$tmp"
    chown root:opikvm "$tmp"; chmod 0640 "$tmp"; mv "$tmp" "$ENV_FILE"
    systemctl restart opikvm-video.service
    systemd-run --quiet --unit="opikvm-web-reload-$(date +%s%N)" --on-active=2s /bin/systemctl restart opikvm.service
    ;;
  *) fail 'Unknown helper command' ;;
esac
