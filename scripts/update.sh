#!/usr/bin/env bash
set -euo pipefail

# Manual entry point uses the same installed root-controlled runner as boot/NM.
# Never execute application/update code from this potentially user-writable clone.
if (( $# )); then
  echo 'Usage: scripts/update.sh' >&2
  exit 2
fi
exec sudo /usr/local/sbin/opikvm-update
