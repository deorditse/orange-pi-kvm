#!/usr/bin/env bash
set -euo pipefail

shopt -s nullglob
for sysdev in /sys/class/video4linux/video*; do
  name=$(basename "$sysdev")
  device=/dev/$name
  driver=$(basename "$(readlink -f "$sysdev/device/driver" 2>/dev/null || true)")
  if [[ $driver != uvcvideo ]]; then
    continue
  fi
  if command -v v4l2-ctl >/dev/null 2>&1; then
    if ! v4l2-ctl -d "$device" --all 2>/dev/null | grep -qE 'Video Capture|Video Capture Multiplanar'; then
      continue
    fi
  fi
  printf '%s\n' "$device"
  exit 0
done

echo 'No USB UVC video capture device found' >&2
exit 1
