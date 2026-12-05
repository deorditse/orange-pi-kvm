#!/usr/bin/env bash
set -u
while true; do
  tailscale status --json >/dev/null 2>&1 || true
  sleep 30
done
