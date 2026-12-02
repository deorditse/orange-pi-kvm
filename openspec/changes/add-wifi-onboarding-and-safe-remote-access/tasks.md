# Tasks

## 1. Baseline and Configuration Model

- [ ] 1.1 Record local and Orange Pi OS, kernel, NetworkManager, Wi-Fi interface, UDC, video-device, and service baseline; verify the commands complete without printing secrets
- [x] 1.2 Add appliance state and password-hash storage with atomic writes and restrictive permissions; verify unit tests cover first-run defaults, completed onboarding, corruption, and credential validation
- [x] 1.3 Extend runtime settings for setup address, network timeouts, video options, helper path, and state path; verify configuration tests cover valid and invalid boundaries

## 2. Wi-Fi Onboarding and Recovery

- [x] 2.1 Add a structured `nmcli` adapter using argument arrays and redacted errors; verify tests cover device discovery, escaped SSIDs, scanning, active client/setup state, and unavailable NetworkManager
- [x] 2.2 Implement setup-profile creation for `OrangePi-KVM-Setup` / `12345678` / `192.168.4.1/24`; verify generated `nmcli` arguments and idempotent behavior in tests
- [ ] 2.3 Implement the client-connect watchdog and fallback state machine; verify tests prove setup restoration after failed activation and the configured deadline is at most 90 seconds
- [x] 2.4 Add the local network reset/setup command; verify it targets only project-owned profiles/state and never prints saved secrets
- [x] 2.5 Add setup API routes for scan, Wi-Fi connection, hostname, credential replacement, onboarding status, and completion; verify API tests reject defaults after onboarding and retain setup mode on failure

## 3. Tailscale Integration

- [x] 3.1 Add machine-readable Tailscale status parsing; verify tests cover connected, logged-out, stopped, unavailable, MagicDNS, and Tailnet IP states
- [x] 3.2 Add auth-key enrollment with secret redaction and no application persistence; verify tests prove the key is absent from responses, stored state, and raised errors
- [x] 3.3 Add interactive login URL generation and polling status; verify tests expose only the URL and resulting connection state
- [x] 3.4 Remove reverse-SSH/VPS installation behavior and ensure Funnel is never enabled; verify repository and installer checks find no enabled public exposure path

## 4. Video Service

- [x] 4.1 Add validated resolution, FPS, format, copy, and quality settings; verify boundary and allowlist tests pass
- [ ] 4.2 Implement a dedicated video worker with UVC rediscovery and bounded latest-frame distribution; verify tests cover missing capture, late capture, ffmpeg restart, malformed frames, and bounded buffering
- [ ] 4.3 Change the authenticated web stream to consume the shared video service; verify multiple clients do not create independent capture processes in integration tests
- [x] 4.4 Add video settings API and controlled service reload/restart; verify invalid values cannot become command arguments

## 5. Device Management and Web UI

- [ ] 5.1 Extend status aggregation for HID nodes, UDC connection, capture, video service, Wi-Fi, Tailscale, IP addresses, and onboarding; verify each component failure remains independently visible
- [x] 5.2 Add a privileged helper with fixed subcommands and strict allowlists for hostname, project service restart, video apply, setup reset, and reboot; verify negative tests reject arbitrary services, shell metacharacters, invalid hostnames, and invalid settings
- [x] 5.3 Add authenticated management API routes for allowlisted restart and confirmed reboot; verify authorization and confirmation failures produce no privileged action
- [ ] 5.4 Build the first-run setup form for Wi-Fi, replacement credentials, hostname, and both Tailscale enrollment methods; verify browser/API integration covers success and recoverable failure
- [ ] 5.5 Add KVM fullscreen, video controls, expanded component status, confirmations, and release-all behavior; verify DOM/browser tests cover fullscreen exit, pointer-lock exit, and management controls

## 6. Service and Installer Integration

- [ ] 6.1 Add separate systemd units for network/setup, video, web, gadget, and Tailscale coordination with explicit ordering and restart policies; verify `systemd-analyze verify` succeeds on all units
- [x] 6.2 Install a port-80 setup path without running the web app as root; verify the selected socket/proxy/capability configuration serves `192.168.4.1` and grants no unrestricted privilege to Python
- [ ] 6.3 Rewrite the clean-system installer to preflight Linux 6.1+, NetworkManager, Wi-Fi, configfs/libcomposite, UDC, dependencies, users/groups, secret directories, sudoers/helper, profiles, and services; verify shell syntax and disposable fixture tests
- [ ] 6.4 Update diagnostics to report hardware, network, Tailscale, and service state with redaction; verify fixture secrets never appear in output
- [ ] 6.5 Update uninstall to remove project-owned units, files, rules, and setup profiles while preserving unrelated NetworkManager and Tailscale state; verify disposable fixture tests
- [x] 6.6 Update README with wiring, clean install, first boot, setup credentials, mandatory credential change, Tailscale, recovery/reset, diagnostics, video tuning, security, and uninstall; verify every acceptance command and URL is documented

## 7. Automated Verification

- [x] 7.1 Run the complete Python unit/integration suite and verify all tests pass without warnings or secret leakage
- [ ] 7.2 Run shell syntax checks, systemd verification, Python compilation, and static repository secret/public-exposure checks; verify every gate passes
- [x] 7.3 Run strict OpenSpec validation and verify proposal, six capability specs, design, and tasks are complete

## 8. Orange Pi Hardware Acceptance

- [ ] 8.1 Deploy to `orangepi@orangepizero2w` only after capturing a recoverable baseline; verify install completes on the actual OS/kernel without claiming unsupported prerequisites
- [ ] 8.2 Reboot without saved Wi-Fi and measure that `OrangePi-KVM-Setup` and `http://192.168.4.1/` are available within 90 seconds
- [ ] 8.3 Complete onboarding with replacement credentials and Wi-Fi, then verify the setup AP disables, `123`/`123` fails, hostname persists, and Wi-Fi survives reboot
- [ ] 8.4 Verify both Tailscale auth-key and interactive-link behavior as available without logging secrets, and verify Tailnet IP or MagicDNS access from the working laptop
- [ ] 8.5 Verify the managed computer enumerates driverless keyboard/mouse and receives keyboard, modifiers, Ctrl+Alt+Delete, relative mouse, wheel, buttons, and release-all input
- [ ] 8.6 Verify capture-at-boot and late-capture streaming, fullscreen, resolution/FPS/quality changes, and acceptable first-release latency/load
- [ ] 8.7 Interrupt Wi-Fi and verify automatic client retry followed by setup-mode recovery; run local reset and verify recovery again
- [ ] 8.8 Verify service restart, safe reboot, post-reboot autostart, diagnostics redaction, and absence of direct public KVM exposure

## 9. Delivery and Archive

- [ ] 9.1 Reconcile implementation evidence into this checklist and leave hardware-gated items unchecked if the physical test cannot be performed
- [ ] 9.2 Configure a Git remote only if a repository URL/account is available, then commit and push the verified tree; verify local and remote branch SHA match
- [ ] 9.3 Archive the OpenSpec change only after every implementation and hardware acceptance task is verified; confirm the active change disappears and all six canonical specs validate strictly
