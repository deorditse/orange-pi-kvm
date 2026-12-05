# Proposal

## Why

The current prototype already exposes basic HID control and an MJPEG capture stream, but it cannot bootstrap itself on a clean Orange Pi, recover when Wi‑Fi is unavailable, or provide secure remote access without manual administration. The device needs a complete first-boot and recovery workflow so it remains reachable after power-on and network failures while never publishing the KVM directly to the Internet.

## What Changes

- Add a first-boot and recovery access point named `OrangePi-KVM-Setup` with WPA2 password `12345678`, device address `192.168.4.1`, and setup credentials `123`/`123`.
- Separate local onboarding (Wi-Fi, replacement panel credentials, hostname) from optional later Tailscale enrollment in the same settings page; local KVM MUST NOT depend on Tailscale authorization.
- Preserve an already connected infrastructure Wi-Fi profile, including `resume-wifi`, instead of replacing working connectivity merely because onboarding is incomplete. Provide secure local-console bootstrap for initial panel access over LAN without enabling public default credentials there.
- Enforce WPA2/RSN with CCMP only on the setup AP and verify a real Mac can associate before relying on recovery mode.
- Return to setup mode within 90 seconds when no saved Wi‑Fi connection can be established.
- Add Tailscale enrollment through either an auth key or an interactive authorization URL; do not require a VPS or expose the KVM with port forwarding or Funnel.
- Complete browser KVM controls: HID keyboard and relative mouse, modifiers, Ctrl+Alt+Delete, release-all, pointer lock, fullscreen, video controls, and hardware/network status.
- Add allowlisted service restart, safe device reboot, and a local command that resets networking and re-enters setup mode.
- Separate HID gadget, web application, video, Wi‑Fi/setup portal, and Tailscale lifecycle into systemd-managed services with explicit ordering, restart behavior, and secret-safe diagnostics.
- Extend the clean-system installer, diagnostics, uninstall flow, automated tests, and README for Debian/Armbian on Orange Pi Zero 2W with Linux 6.1+.
- Remove the reverse-SSH/VPS path from the installed product in favor of Tailscale-only remote access.
- Check the configured GitHub repository's `main` branch on each boot with connectivity and each subsequent infrastructure-network connection. Apply new revisions through serialized staged updates with health checks and rollback; offline or failed updates must leave KVM and networking available.

## Capabilities

### New Capabilities

- `usb-hid-kvm`: USB gadget keyboard/mouse creation and browser-originated HID control of the managed computer.
- `video-streaming`: USB UVC HDMI capture discovery, low-latency browser streaming, runtime video settings, and late-device recovery.
- `wifi-onboarding`: setup access point, captive setup panel, Wi‑Fi enrollment, credential replacement, hostname configuration, and network recovery.
- `tailscale-remote-access`: secure Tailnet enrollment, status, MagicDNS/IP access, and prohibition of direct Internet publication.
- `device-management`: consolidated status, allowlisted service restart, safe reboot, fullscreen UI, and local setup reset.
- `installation-service-lifecycle`: clean installation, least-privilege service layout, boot ordering, automatic recovery, diagnostics, uninstall, and secret-safe logging.
- `automatic-updates`: boot/network-triggered main-branch checks, trusted-source staged deployment, revision status, health validation, and rollback.

### Modified Capabilities

None. This repository has no canonical OpenSpec capabilities yet.

## Impact

- Python application: `src/opikvm/` gains network, Tailscale, settings, privileged-action, video-service, and status behavior.
- Web client: `web/` gains onboarding, network/Tailscale configuration, fullscreen, video controls, and system actions.
- Platform integration: `scripts/` and `systemd/` gain NetworkManager setup, Tailscale integration, separate services, reset/recovery commands, diagnostics, and clean uninstall.
- Configuration and secrets: `/etc/opikvm/` or equivalent root-controlled files store onboarding state and secrets; the web process remains unprivileged.
- Dependencies: NetworkManager, Tailscale, ffmpeg/v4l2, configfs/libcomposite, and Python runtime packages.
- Hardware acceptance: real Orange Pi USB Device Controller, USB host capture, managed-computer HID enumeration, reboot, Wi‑Fi loss, and Tailnet access must be verified before archive.
- Delivery: commit/push to `deorditse/orange-pi-kvm`, deploy the exact verified SHA, preserve the current SSH recovery path, and document redistribution and the security trust placed in automatic `main` updates.
