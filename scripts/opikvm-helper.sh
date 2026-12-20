#!/usr/bin/env bash
set -euo pipefail
# Privileged Python module lookup must never begin in the caller's checkout.
cd /
export PYTHONNOUSERSITE=1

SETUP_PROFILE=opikvm-setup
CLIENT_PROFILE=opikvm-client
ENV_FILE=/etc/opikvm/runtime.env

fail() { echo "$1" >&2; exit 2; }
valid_hostname() { [[ $1 =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$ ]]; }

command=${1:-}
# Enforce the credential state in the privileged boundary as well as HTTP.
# provision/complete-state perform their own locked current-proof checks.
case "$command" in
  restart|reboot|hostname|transaction-status|transaction-latest|wifi-connect|setup-mode|tailscale-key|tailscale-login|tailscale-login-retry|tailscale-interactive|tailscale-login-url|setup-update-status|setup-update-check|setup-update-continue|video)
    env PYTHONPATH=/opt/orange-pi-kvm/src KVM_STATE_PATH=/etc/opikvm/state.json /opt/orange-pi-kvm/.venv/bin/python -m opikvm.state_cli require-configured
    ;;
esac
case "$command" in
  setup-update-status)
    [[ $# -eq 1 ]] || fail 'Unexpected arguments'
    exec /usr/local/sbin/opikvm-update --setup-status
    ;;
  setup-update-check)
    [[ $# -eq 1 ]] || fail 'Unexpected arguments'
    exec /usr/local/sbin/opikvm-update --setup-check
    ;;
  setup-update-continue)
    [[ $# -eq 2 && ${2:-} =~ ^[0-9a-f]{32}$ ]] || fail 'Invalid update operation identity'
    exec /usr/local/sbin/opikvm-update --setup-continue "$2"
    ;;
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
  provision)
    exec env PYTHONPATH=/opt/orange-pi-kvm/src KVM_STATE_PATH=/etc/opikvm/state.json /opt/orange-pi-kvm/.venv/bin/python -m opikvm.provisioning submit
    ;;
  transaction-status)
    exec env PYTHONPATH=/opt/orange-pi-kvm/src KVM_STATE_PATH=/etc/opikvm/state.json /opt/orange-pi-kvm/.venv/bin/python -m opikvm.provisioning status "${2:-}"
    ;;
  transaction-latest)
    exec env PYTHONPATH=/opt/orange-pi-kvm/src KVM_STATE_PATH=/etc/opikvm/state.json /opt/orange-pi-kvm/.venv/bin/python -m opikvm.provisioning latest
    ;;
  wifi-connect)
    # Compatibility entrypoint: the detached root worker takes the network flock.
    exec env PYTHONPATH=/opt/orange-pi-kvm/src KVM_STATE_PATH=/etc/opikvm/state.json /opt/orange-pi-kvm/.venv/bin/python -m opikvm.provisioning wifi-connect "${2:-}" "${3:-no}"
    ;;
  setup-mode)
    exec 9>/run/opikvm-network.lock
    chmod 0600 /run/opikvm-network.lock
    flock -x -w 5 9 || fail 'Another network action is active'
    nmcli --wait 20 connection up "$SETUP_PROFILE" >/dev/null 2>&1 || fail 'Setup activation failed'
    ;;
  tailscale-key)
    IFS= read -r key || key=
    [[ $key == tskey-* ]] || fail 'Tailscale auth key is invalid'
    keyfile=$(mktemp /etc/opikvm/.tskey.XXXXXX)
    trap 'rm -f "$keyfile"' EXIT
    chmod 0600 "$keyfile"
    printf '%s' "$key" >"$keyfile"
    timeout 60 tailscale up --auth-key="file:$keyfile" --accept-dns=true >/dev/null 2>&1 || fail 'Tailscale enrollment failed'
    rm -f "$keyfile"; trap - EXIT
    ;;
  tailscale-login)
    [[ $# -eq 1 ]] || fail 'Unexpected arguments'
    exec /usr/bin/python3 -I /opt/orange-pi-kvm/src/opikvm/tailscale_enrollment.py login
    ;;
  tailscale-login-retry)
    [[ $# -eq 1 ]] || fail 'Unexpected arguments'
    exec /usr/bin/python3 -I /opt/orange-pi-kvm/src/opikvm/tailscale_enrollment.py retry
    ;;
  tailscale-interactive)
    fail 'Radio-switching enrollment retired; use tailscale-login on the active network'
    ;;
  tailscale-login-url)
    [[ $# -eq 1 ]] || fail 'Unexpected arguments'
    exec /usr/bin/python3 -I /opt/orange-pi-kvm/src/opikvm/tailscale_enrollment.py url
    ;;
  video)
    size=${2:-}; fps=${3:-}; quality=${4:-}
    case "$size" in 640x480|1280x720|1920x1080) ;; *) fail 'Video size is invalid' ;; esac
    case "$fps" in 10|15|20|25|30|60) ;; *) fail 'Video FPS is invalid' ;; esac
    [[ $quality =~ ^[0-9]+$ ]] && (( quality >= 2 && quality <= 31 )) || fail 'Video quality is invalid'
    tmp=$(mktemp /etc/opikvm/.runtime.env.XXXXXX)
    trap 'rm -f "$tmp"' EXIT
    awk '!/^KVM_VIDEO_(SIZE|FPS|QUALITY)=/' "$ENV_FILE" >"$tmp"
    printf 'KVM_VIDEO_SIZE=%s\nKVM_VIDEO_FPS=%s\nKVM_VIDEO_QUALITY=%s\n' "$size" "$fps" "$quality" >>"$tmp"
    chown root:opikvm "$tmp"; chmod 0640 "$tmp"; mv "$tmp" "$ENV_FILE"
    systemctl restart opikvm-video.service
    systemd-run --quiet --unit="opikvm-web-reload-$(date +%s%N)" --on-active=2s /bin/systemctl restart opikvm.service
    ;;
  *) fail 'Unknown helper command' ;;
esac
