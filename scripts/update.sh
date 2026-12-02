#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

[[ -d .git ]] || { echo 'Run this command from a Git clone of orange-pi-kvm.' >&2; exit 1; }
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo 'The checkout has local changes; commit or discard them before updating.' >&2
  exit 1
fi

git fetch origin main
git merge --ff-only origin/main

sudo "$ROOT/scripts/install.sh"
sudo systemctl restart opikvm-video.service opikvm.service opikvm-tailscale.service opikvm-network.service

printf '\nUpdate complete. Current revision: '
git rev-parse --short HEAD
sudo systemctl --no-pager --full status opikvm.service opikvm-network.service opikvm-video.service opikvm-tailscale.service | sed -n '1,80p'
