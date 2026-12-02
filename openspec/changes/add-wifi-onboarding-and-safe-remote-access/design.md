# Design

## Context

See `proposal.md` for motivation. The repository currently has a FastAPI process that serves static UI, opens an ffmpeg MJPEG process per stream request, writes HID reports to `/dev/hidg0` and `/dev/hidg1`, and is installed with systemd. It assumes network connectivity and installer-provided credentials. Orange Pi Zero 2W commonly has one Wi-Fi radio, USB0 is the only gadget-capable port, `/dev/video0` may be a non-UVC Cedrus device, and changing Wi-Fi can terminate the SSH session used for installation.

## Goals / Non-Goals

**Goals:**

- Make first boot and network recovery deterministic and recoverable on a single Wi-Fi radio.
- Keep the web process unprivileged while allowing a narrow set of system changes.
- Separate independently failing hardware/network components into observable service boundaries.
- Preserve the existing simple HID and MJPEG path where it satisfies acceptance tests.
- Make all secret-bearing flows non-echoing and journal-safe.

**Non-Goals:**

- Public Internet exposure, Tailscale Funnel, reverse SSH, or router port forwarding.
- Power switching, virtual media, BIOS-specific automation, or absolute tablet HID.
- Mandatory WebRTC in the first release.
- Supporting arbitrary Linux network managers in one implementation; the installer detects and requires NetworkManager for managed onboarding.

## Decisions

### 1. NetworkManager owns both client and setup profiles

Use `nmcli` argument arrays and NetworkManager connection profiles. The setup profile uses `192.168.4.1/24`, shared IPv4, SSID `OrangePi-KVM-Setup`, and WPA2 password `12345678`. A watchdog first tries saved client profiles, then activates setup mode before the 90-second deadline.

Alternative considered: hostapd + dnsmasq. It offers more captive-portal control but creates competing ownership of one radio and more failure modes on Armbian. NetworkManager's shared mode is the simpler v1.

### 2. A privileged helper exposes fixed operations

The FastAPI process remains `opikvm`. Root-required actions are performed by an installed helper invoked through tightly scoped sudoers rules. The helper accepts only structured subcommands and validates service names, hostnames, video values, and network operations; it never accepts arbitrary shell fragments. Python subprocess calls use argument arrays and redacted errors.

Alternative considered: run FastAPI as root. Rejected because browser-reachable code would gain unnecessary system authority.

### 3. Persistent state is split from secrets

Store non-secret appliance state as root-owned JSON under `/etc/opikvm/` with an atomic temp-file/rename flow. Store password hashes rather than plaintext panel passwords. Let NetworkManager store Wi-Fi secrets in root-readable connection profiles. Consume a Tailscale auth key once through stdin/argument handling supported by the installed CLI and do not write it into application state.

The legacy base64 panel password is migrated during installation and is not considered secure storage.

### 4. Setup authentication is state-dependent

While onboarding is incomplete, `123`/`123` is valid only for the setup interface. Completion requires a non-default username and password meeting policy. After atomic completion, defaults are rejected. Normal API and KVM routes always require authentication; setup mutation endpoints additionally require that the request originates through setup mode according to server-observed network state.

### 5. Video is a dedicated long-running service

A video worker discovers a UVC device and owns ffmpeg. It writes the most recent JPEG frame to a bounded local distribution mechanism consumed by the web process. For implementation simplicity, a Unix-domain socket or loopback-only MJPEG endpoint may be used, but it must have bounded memory and reconnect when capture appears late. The web service authenticates clients before relaying frames.

Alternative considered: keep one ffmpeg process per browser. Rejected because multiple clients multiply capture access and CPU usage. WebRTC remains a later change if measured MJPEG latency or bandwidth fails acceptance.

### 6. systemd units are independent but ordered

- `opikvm-gadget.service`: oneshot, configfs gadget creation, before web.
- `opikvm-network.service`: long-running Wi-Fi/setup state machine, after NetworkManager.
- `opikvm-video.service`: restartable capture worker, does not block web/network.
- `opikvm.service`: unprivileged API/UI, after local filesystems and optionally gadget.
- `opikvm-tailscale.service`: coordinates status/enrollment after `tailscaled` and network availability without owning the distro's `tailscaled.service`.

The web UI remains available when video or Tailscale is down.

### 7. Captive behavior has a guaranteed manual URL

The guaranteed setup path is `http://192.168.4.1/` on port 80. Common captive-detection HTTP paths and optional DNS redirection may be provided, but automatic OS popup is not an acceptance requirement because client behavior varies. No HTTPS interception is attempted.

### 8. Status uses observable kernel/service state

HID device nodes, UDC state, selected UVC device, NetworkManager state, Tailscale JSON status, onboarding state, and systemd service state are reported separately. `UDC configured` is the software proxy for a connected managed computer; actual driverless HID enumeration is a physical acceptance step.

## Risks / Trade-offs

- [Default setup passwords are public] → Limit them to setup mode, require replacement before completion, disable setup AP after success, and document physical/local exposure.
- [Single-radio Wi-Fi transition can strand the user] → Use a bounded activation watchdog and always restore the setup profile after failure.
- [Installer over SSH can disconnect itself] → Install profiles and services without activating the new network state until an explicit final step; print recovery instructions first.
- [NetworkManager may not manage the board's Wi-Fi] → Preflight and fail clearly rather than mixing managers.
- [MJPEG uses more bandwidth than WebRTC/H.264] → Prefer capture-native MJPEG, bound buffering, expose tuning, and measure on real hardware before deciding on a WebRTC follow-up.
- [Tailscale CLI behavior varies by version] → Query machine-readable status and treat enrollment output as untrusted/redacted; verify the installed version on the board.
- [Port 80 requires privilege] → Use systemd socket/proxy capability or a narrow redirect/proxy owned by root; do not grant the Python process unrestricted root.

## Migration Plan

1. Capture current repository and board baseline.
2. Install new files alongside existing files and create `/etc/opikvm/` state with restrictive ownership.
3. Migrate existing panel credentials to the new credential store or deliberately mark onboarding incomplete for a clean install.
4. Install and daemon-reload all units and privileged rules without immediately switching Wi-Fi.
5. Run diagnostics, then enable services and reboot.
6. Verify setup AP, onboarding, Wi-Fi, Tailscale, HID, video, and recovery on hardware.
7. Rollback by disabling new units and restoring the previous `/opt/orange-pi-kvm`, env file, and service files; the uninstall path must not delete unrelated network profiles.

## Open Questions

- The board inspection must confirm the active Wi-Fi interface name, NetworkManager ownership, UDC name, and capture device formats. These values affect deployment configuration but not the behavior contract or architecture.
