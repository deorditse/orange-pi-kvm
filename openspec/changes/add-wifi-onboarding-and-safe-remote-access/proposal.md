# Proposal

## Why

The appliance needs a complete first-boot and recovery workflow that stays locally reachable without publishing KVM to the Internet. Much of the original change is implemented, but the user's screenshot shows that the console-token entry screen is still too complicated: the revised first-login flow must require only ordinary login followed by password replacement, while preserving the existing network and control safeguards.

## What Changes

- Add a first-boot and recovery access point named `OrangePi-KVM-Setup` with WPA2 password `12345678` and device address `192.168.4.1`.
- **BREAKING — revised scope approved:** replace the mandatory console-token first-run page and old `123`/`123` panel defaults with a simple login using `admin` / `12345678` on the local setup AP or HTTPS infrastructure LAN. Immediately after this login require a new password; retaining `admin` is allowed and changing the login is optional. No hostname, Wi-Fi or Tailscale fields are required for password replacement.
- Keep video, input and administrative/network actions server-blocked until password replacement succeeds. Use browser login sessions rather than relying on a native browser Basic-Auth dialog; preserve authenticated API compatibility and enforce same-origin/CSRF protections. Defaults are not accepted through Tailscale or public access.
- Separate mandatory password replacement from a required connection wizard: choose Wi-Fi from a visible network list and enter its password, authorize Tailscale, then explicitly verify the observed connection. KVM and non-setup APIs remain blocked until verification succeeds. Preserve working LAN and saved credentials; after successful verification, temporary Tailscale loss does not disable LAN KVM.
- Preserve an already connected infrastructure Wi-Fi profile, including `resume-wifi`, instead of replacing working connectivity merely because first login is unfinished. The console bootstrap is no longer the ordinary user entry path; its existing privileged recovery capability can remain, without weakening its safeguards.
- Enforce WPA2/RSN with CCMP only on the setup AP and verify a real Mac can associate before relying on recovery mode.
- Return to setup mode within 90 seconds when no saved Wi‑Fi connection can be established.
- Add Tailscale enrollment through either an auth key or an interactive authorization URL; do not require a VPS or expose the KVM with port forwarding or Funnel.
- Clarify the approved private-access UI: make browser authorization the primary action after Wi-Fi is usable, keep auth keys advanced, explain the client-side Tailscale prerequisite and separate panel credentials, and provide a copyable HTTPS dashboard link derived only from this appliance's own tailnet identity. Opening that link leads to the ordinary login/dashboard, not another setup portal or SSH tunnel.
- **Header status revision — approved with connection wizard:** keep two compact, independent Wi-Fi and Tailscale indicators visible in the authenticated top menu during setup and ordinary use. Show actual SSID/tailnet names and connected, pending, recovery-AP and unavailable states; password-replacement screens remain restricted.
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
- Authentication: browser login/session/logout, narrowly scoped mandatory-password-change state, atomic credential migration, cookie/CSRF and stale-session revocation tests. Existing configured credentials are not reset to defaults by installation or update.
- Dependencies: NetworkManager, Tailscale, ffmpeg/v4l2, configfs/libcomposite, and Python runtime packages.
- Hardware acceptance: real Orange Pi USB Device Controller, USB host capture, managed-computer HID enumeration, reboot, Wi‑Fi loss, and Tailnet access must be verified before archive.
- Delivery: commit/push to `deorditse/orange-pi-kvm`, deploy the exact verified SHA, preserve the current SSH recovery path, and document redistribution and the security trust placed in automatic `main` updates.

## Revised Approval Scope

The requested first-login flow changes the previously approved rule forbidding factory login on infrastructure LAN. A shared factory password allows another local client to claim an unconfigured device first; mandatory password replacement does not remove that first-claim risk. After the validated artifacts were delivered, the user approved the revised combined scope with «приступай»: login `admin`, password `12345678`, local-only first claim, mandatory new password, optional login change, session/CSRF protections, preservation of existing credentials and Wi-Fi, tests/review, commit/push and deployment. Existing hardware and external-access archive gates remain open.

After the validated artifact set was delivered, the user required the sequential Wi-Fi → Tailscale → connection-verification wizard and then explicitly authorized the combined revision with «выполняй», renewed by «продолжай». This approval covers implementation, tests/review, commit/push and staged deployment of the wizard and header indicators. Existing physical and external-access archive gates remain open; the agent does not choose passwords, authorize the owner account or blindly switch the only working radio.
