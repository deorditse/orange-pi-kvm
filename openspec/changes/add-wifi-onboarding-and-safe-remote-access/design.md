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

Use `nmcli` argument arrays and NetworkManager connection profiles. The setup profile uses `192.168.4.1/24`, shared IPv4, SSID `OrangePi-KVM-Setup`, and WPA2 password `12345678`, with explicit RSN protocol and CCMP pairwise/group ciphers (no WPA1/TKIP). The watchdog preserves any active infrastructure Wi-Fi connection with usable LAN addressing, including manually recovered `resume-wifi`. It tries saved infrastructure profiles before activating setup mode within 90 seconds. Missing Internet access alone is not Wi-Fi failure: LAN KVM must continue to work offline. On a single radio AP and infrastructure modes are exclusive; a stable recovery AP is not interrupted every 30 seconds for blind retries. Explicit UI connect or a reboot retries saved Wi-Fi; invalid credentials restore AP within the deadline.

Alternative considered: hostapd + dnsmasq. It offers more captive-portal control but creates competing ownership of one radio and more failure modes on Armbian. NetworkManager's shared mode is the simpler v1.

### 2. A privileged helper exposes fixed operations

The FastAPI process remains `opikvm`. Root-required actions are performed by an installed helper invoked through tightly scoped sudoers rules. The helper accepts only structured subcommands and validates service names, hostnames, video values, and network operations; it never accepts arbitrary shell fragments. Python subprocess calls use argument arrays and redacted errors.

Alternative considered: run FastAPI as root. Rejected because browser-reachable code would gain unnecessary system authority.

### 3. Persistent state is split from secrets

Store non-secret appliance state as root-owned JSON under `/etc/opikvm/` with an atomic temp-file/rename flow. Store password hashes rather than plaintext panel passwords. Let NetworkManager store Wi-Fi secrets in root-readable connection profiles. Consume a Tailscale auth key once through stdin/argument handling supported by the installed CLI and do not write it into application state.

The legacy base64 panel password is migrated during installation and is not considered secure storage.

### 4. Setup authentication is state-dependent

While onboarding is incomplete, `123`/`123` is valid only for the setup interface and only for provisioning, never KVM input. Completion requires a non-default username and password meeting policy. After atomic completion, defaults are rejected. Normal API and KVM routes always require authentication. Initial LAN provisioning uses a root-authorized console command that generates a short-lived single-use bootstrap token, verified through a dedicated HTTPS provisioning flow; it does not enable default credentials on LAN. Tokens are hashed at rest, rate-limited, excluded from logs, expire after 10 minutes, and are invalidated on use or replacement. Proxy trust must be restricted to the local nginx boundary; untrusted forwarded headers cannot grant setup access.

#### Reachability matrix

The managed computer connects through USB HID and HDMI capture, not appliance Wi-Fi. The browser client connects through one of these network modes:

| State | Browser address | Credentials | Allowed operations |
| --- | --- | --- | --- |
| Clean boot, no saved working Wi-Fi | `http://192.168.4.1/` on setup AP | `123/123` | Wi-Fi, hostname, replacement credentials; no KVM input |
| Incomplete setup, existing working LAN | `https://LAN_IP/` | Single-use local-console bootstrap token | Set initial panel credentials/hostname while keeping active Wi-Fi |
| Configured, infrastructure Wi-Fi | `https://LAN_IP/` | Saved panel credentials | KVM and all settings including Tailscale; no Tailscale prerequisite |
| Configured, Wi-Fi recovery AP | `http://192.168.4.1/` | Saved panel credentials | Recovery/settings and KVM if capture/USB available |
| Configured, tailnet online | `https://TAILSCALE_IP/` or MagicDNS | Saved panel credentials | KVM and settings under tailnet ACLs |

HTTP is confined to the setup-interface path; LAN uses HTTPS with a documented self-signed-certificate warning. A working infrastructure connection is not sacrificed to display initial setup. For an explicit network change, the UI explains the expected disconnection, commits a transaction result retrievable after reconnect, and provides target addresses. Credentials, hostname, and network handoff must be coordinated without a watcher racing the transition. Failed network replacement retains the previous profile and restores it or AP; remote recovery must not depend on a request handler surviving disconnection.

#### Tailscale is a separate settings action

After local enrollment the same settings page offers auth-key or interactive-link enrollment, live status and tailnet addresses. Neither action requests Wi-Fi credentials or switches the radio. An unauthenticated/failed Tailscale daemon does not revoke local credentials, prevent KVM, or force AP mode. The former AP/client/AP interactive dance is retired in favor of stable Wi-Fi followed by Tailscale authorization.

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
5. On the recovered board, keep the network watchdog disabled until the connectivity-preservation tests pass; retain `resume-wifi`, SSH access, existing credentials and device configuration. Configure secure LAN bootstrap through local console if needed. Install the corrected AP profile without activating it. Arm a timed rollback to known-good Wi-Fi before any intentional AP test; cancel it only after successful real-client association and panel access.
6. Verify setup AP, onboarding, Wi-Fi, Tailscale, HID, video, and recovery on hardware.
7. Rollback by disabling new units and restoring the previous `/opt/orange-pi-kvm`, env file, and service files; the uninstall path must not delete unrelated network profiles.

### systemd 247 privilege-transition compatibility

The chosen web boundary is an unprivileged `opikvm` process invoking only a fixed root-owned sudo helper. On systemd 247 several hardening switches implicitly set kernel NoNewPrivs even when `systemctl show` reports `NoNewPrivileges=no`: ProtectKernelTunables, ProtectKernelModules, ProtectKernelLogs, RestrictSUIDSGID, LockPersonality and MemoryDenyWriteExecute are incompatible with that deliberate transition. Omit those switches from the web unit only; preserve User/Group, ProtectSystem=strict, ProtectHome, PrivateTmp, ProtectControlGroups and narrow writable directories. Other services which do not use sudo retain their own hardening. Validate the actual `/proc/PID/status` and a sandboxed helper invocation, not only unit text or systemctl's configured-value report.

### Automatic update architecture

Use a boot oneshot plus a NetworkManager infrastructure `up` dispatcher hook to enqueue the same updater. A lock coalesces overlapping triggers; a successful current-SHA check does not restart services. Offline triggers have bounded network timeouts and are nonfatal; no periodic polling is required by this scope. Dispatcher hooks enqueue work rather than blocking NetworkManager. Updater restart must not recursively trigger an endless update loop.

Fetch only `main` from the root-controlled configured repository (`https://github.com/deorditse/orange-pi-kvm.git` for this board) into a dedicated root-owned checkout, not the writable user's SSH clone. Verify origin identity and a fast-forward relationship; reject divergence/rewind, local modifications, and submodule/foreign hooks. HTTPS transport authenticates the source; unsigned main commits are trusted, so repository write access is effectively device-code/root authority and must be documented. Updates do not require a GitHub private key or token on a public-repository installation.

Stage immutable SHA-addressed releases and dependencies before switching a current-release pointer. Refactor the existing destructive full installer out of the routine update path: no apt upgrade, network-profile recreation, env-file reset, credential reset, gadget rebind, or host reboot for a normal application update. Preserve state, settings, TLS keys and NetworkManager profiles outside release directories. Apply only allowlisted project platform resources; validate syntax and systemd configuration before switching. Restart only affected runtime units. Run bounded loopback application and component health checks independent of capture/Tailscale presence. If health fails, switch back and restore affected unit/config files, then restart the previous release. Power interruption recovery must select the last committed healthy release. Keep one previous release and expose current/available SHA, last-check result and rollback error in authenticated settings.

Alternative considered: run `git pull && install.sh` as root at every network event. Rejected: it consumes user-writable source, deletes the live install, overwrites configuration, reruns apt/pip, and restarts the network service that can sever SSH. Automatic schema-breaking migrations are excluded; unsupported upgrades leave the current release serving and report an actionable error.

### Live discovery evidence for the revised scope

SSH to `orangepi@192.168.0.162` succeeds. The active infrastructure profile is `resume-wifi`; network watchdog is inactive; web/video/gadget services and tailscaled are active. Kernel is `6.1.31-sun50iw9`; UDC `musb-hdrc.5.auto` reports `configured`, and `/dev/hidg0` and `/dev/hidg1` exist. This proves USB enumeration state, not actual received keyboard/mouse actions. The only enumerated video device is **Cedrus**, `/dev/video0`, with ST12/NV12 formats; no UVC HDMI capture is currently detected. Do not claim HDMI video works until actual UVC hardware is enumerated and frames are received. The current board checkout is `3ba4cce2f5cf273b1d0edbb9d2c40db2df29fd46`; the RSN/CCMP fix exists locally/remotely but has not yet been deployed. Noninteractive broad sudo is unavailable and any required privileged authorization must be performed locally, never by collecting a password in chat.

## Open Questions

- The board inspection must confirm the active Wi-Fi interface name, NetworkManager ownership, UDC name, and capture device formats. These values affect deployment configuration but not the behavior contract or architecture.
