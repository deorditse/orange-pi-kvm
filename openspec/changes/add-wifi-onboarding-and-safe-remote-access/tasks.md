# Tasks

## 1. Baseline and Configuration Model

- [x] 1.1 Record local and Orange Pi OS, kernel, NetworkManager, Wi-Fi interface, UDC, video-device, and service baseline; verify the commands complete without printing secrets
- [x] 1.2 Add appliance state and password-hash storage with atomic writes and restrictive permissions; verify unit tests cover first-run defaults, completed onboarding, corruption, and credential validation
- [x] 1.3 Extend runtime settings for setup address, network timeouts, video options, helper path, and state path; verify configuration tests cover valid and invalid boundaries

## 2. Wi-Fi Onboarding and Recovery

- [x] 2.1 Add a structured `nmcli` adapter using argument arrays and redacted errors; verify tests cover device discovery, escaped SSIDs, scanning, active client/setup state, and unavailable NetworkManager
- [x] 2.2 Implement setup-profile creation for `OrangePi-KVM-Setup` / `12345678` / `192.168.4.1/24`; verify generated `nmcli` arguments and idempotent behavior in tests
- [ ] 2.3 Implement the client-connect watchdog and fallback state machine; verify tests prove setup restoration after failed activation and the configured deadline is at most 90 seconds
- [x] 2.4 Add the local network reset/setup command; verify it targets only project-owned profiles/state and never prints saved secrets
- [ ] 2.5 Reconcile setup APIs with local-only onboarding, asynchronous network handoff and secure LAN bootstrap; verify credentials commit atomically, transaction results survive reconnect, invalid credentials preserve recovery, and spoofed proxy headers cannot authorize defaults

## 3. Tailscale Integration

- [x] 3.1 Add machine-readable Tailscale status parsing; verify tests cover connected, logged-out, stopped, unavailable, MagicDNS, and Tailnet IP states
- [ ] 3.2 Reverify auth-key enrollment as an independent authenticated settings action after local onboarding; verify tests prove no Wi-Fi switching and no key in responses, argv, stored state, logs or raised errors
- [ ] 3.3 Replace the onboarding AP/client/AP interactive flow with enrollment on the active network; verify URL polling, expired links, failed enrollment and local KVM while logged out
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
- [ ] 6.6 Update README with revised first-boot/LAN/bootstrap reachability, wiring, credentials, independent Tailscale setup, recovery/reset, diagnostics, video tuning, update trust/disable/rollback, redistribution and uninstall; verify every acceptance command and URL is documented

## 7. Automated Verification

- [x] 7.1 Rerun the complete Python unit/integration suite against the revised implementation and verify all tests pass without warnings or secret leakage
- [ ] 7.2 Run shell syntax checks, systemd verification, Python compilation, and static repository secret/public-exposure checks; verify every gate passes
- [x] 7.3 Run strict OpenSpec validation and verify proposal, seven capability specs, design, and tasks are complete and consistent with execution evidence

## 8. Orange Pi Hardware Acceptance

- [ ] 8.1 Deploy to `orangepi@orangepizero2w` only after capturing a recoverable baseline; verify install completes on the actual OS/kernel without claiming unsupported prerequisites
- [ ] 8.2 Reboot without saved Wi-Fi and measure that `OrangePi-KVM-Setup` and `http://192.168.4.1/` are available within 90 seconds
- [ ] 8.3 Complete local onboarding without Tailscale; verify replacement credentials, LAN KVM access, AP disabled, defaults rejected, hostname persisted, and Wi-Fi survives reboot; separately verify secure LAN bootstrap without disrupting resume-wifi
- [ ] 8.4 Verify both Tailscale auth-key and interactive-link behavior as available without logging secrets, and verify Tailnet IP or MagicDNS access from the working laptop
- [ ] 8.5 Verify the managed computer enumerates driverless keyboard/mouse and receives keyboard, modifiers, Ctrl+Alt+Delete, relative mouse, wheel, buttons, and release-all input
- [ ] 8.6 Verify capture-at-boot and late-capture streaming, fullscreen, resolution/FPS/quality changes, and acceptable first-release latency/load
- [ ] 8.7 Interrupt Wi-Fi and verify automatic client retry followed by setup-mode recovery; run local reset and verify recovery again
- [ ] 8.8 Verify service restart, safe reboot, post-reboot autostart, diagnostics redaction, and absence of direct public KVM exposure

## 9. Delivery and Archive

- [ ] 9.1 Reconcile implementation evidence into this checklist and leave hardware-gated items unchecked if the physical test cannot be performed
- [ ] 9.2 Configure a Git remote only if a repository URL/account is available, then commit and push the verified tree; verify local and remote branch SHA match
- [ ] 9.3 Archive the OpenSpec change only after every implementation and hardware acceptance task is verified; confirm the active change disappears and all seven canonical specs validate strictly

## 10. Reachability Regression Prevention

- [ ] 10.1 Add state-machine tests for existing manual infrastructure profiles, incomplete onboarding, LAN-only connectivity, no saved profiles, failed activation, stable recovery AP and reboot retry; verify bounded fallback within 90 seconds using a deterministic clock
- [ ] 10.2 Add secure 10-minute single-use LAN bootstrap with local privileged issuance and rate limiting; verify expiry, reuse, invalidation, authentication boundaries, no token logging and no default LAN access
- [ ] 10.3 Build a unified settings page with independent network, credential, hostname, Tailscale, video and software sections; verify browser flows and recoverable errors without mandatory Tailscale or repeated Wi-Fi submission
- [ ] 10.4 Before hardware AP testing arm a timed rollback to resume-wifi; verify actual macOS RSN/CCMP association, DHCP, setup page and SSH recovery, recording results without claiming a unit test proves radio compatibility

## 11. Automatic Updates

- [x] 11.1 Refactor full installation into non-destructive initial/migration and staged application-update paths; verify fixture tests preserve env/settings/TLS/state/profiles and do not rerun apt, reset Wi-Fi or rebind HID for routine updates
- [x] 11.2 Implement root-owned configured main-source fetch and SHA validation with serialized locking; verify temporary Git-repository fixtures cover changed/unchanged revisions, invalid origin, dirty checkout, divergence/rewind, offline timeouts and concurrent triggers
- [x] 11.3 Implement staged immutable releases, bounded health checks, activation journal, prior release/platform-file rollback and interrupted-boot recovery; verify preparation failure, activation failure and interruption fixtures leave or restore the previous healthy version
- [ ] 11.4 Install boot check and nonblocking NetworkManager infrastructure-up trigger; verify systemd validation, no AP/tailnet self-trigger loop, reconnect check, unchanged-SHA no-op and offline nonfatal startup
- [ ] 11.5 Expose actual installed/available SHA and update outcomes in authenticated settings; verify API/browser tests, no secret exposure and persisted rollback status
- [ ] 11.6 On the board verify a controlled main-branch upgrade, unchanged-main no-op, offline startup, reconnect check and rollback; compare before/after settings fingerprints without printing secrets, and verify SSH remains reachable

## 12. Revised Delivery Evidence

- [ ] 12.1 Run independent security/logic review of networking, bootstrap, update trust/rollback and HID/video boundaries; remediate all blocking findings and rerun relevant tests
- [ ] 12.2 Verify local HEAD, remote main and deployed SHA match after commit/push/deployment; recheck LAN page, SSH, service state and actual hardware status before reporting delivery

## 13. Independent Review Remediation

- [ ] 13.1 Reject foreign, missing and malformed WebSocket Origin before HID admission; revoke active control after credential replacement and release held input before allowing a new controller; verify negative/positive API fixtures and fresh review
- [x] 13.2 Remove privileged updater subprocess working-directory/module-import hijacks; verify real malicious venv.py/pip.py fixture rejection with isolated Python and trusted cwd
- [x] 13.3 Enforce the absolute updater health deadline during slow-drip HTTP reads and before success; verify actual slow loopback responses and restored-release health before live rollback success
- [x] 13.4 Verify all Pydantic models import and API tests run on the board's actual Python 3.9.2; use supported runtime-inspected typing instead of relying only on future annotations
- [ ] 13.5 Resolve brief watchdog-lock contention without discarding accepted network handoffs, grant in-progress DHCP a bounded grace period, recognize generated Wi-Fi profiles and show manual connected LAN as ready; verify deterministic lock/clock/parser/DOM tests
- [ ] 13.6 Verify root-controlled atomic runtime.env migration and writable-directory sandbox behavior, secret-safe diagnostics, and reset/removal of generated project-only profiles; rerun original negative fixtures and fresh acceptance review
- [ ] 13.7 Correct implicit NoNewPrivileges on systemd 247 for the sudo-helper web boundary; retain unprivileged UID, filesystem/cgroup protections and the root command allowlist, and verify an actual sandbox helper call plus deployed process NoNewPrivs

## 14. Simple Everyday Dashboard

- [x] 14.1 Simplify existing HTML/CSS/JS without backend/security/network changes: primary remote screen, plain connect/disconnect/fullscreen controls, one settings entry, and closed-by-default advanced diagnostics; preserve every existing capability and release-all boundary
- [x] 14.2 Add red/green UI tests for minimal default visibility, advanced disclosure, onboarding isolation, connect/disconnect state, settings navigation and stale socket callback ownership; rerun all existing frontend and Python regressions
- [x] 14.3 Render and inspect actual frontend layout at desktop and mobile widths using clearly identified local UI fixtures where authentication prevents production capture; verify no overflow and keep physical-video acceptance separate
- [x] 14.4 Review, commit/push and deploy the exact tested UI revision without disconnecting Wi-Fi; verify the served HTML/CSS/JS and health from the board before reporting delivery

## Revision Notes

The user's dashboard simplification request clarifies the already-approved simple single-panel product: preserve all capabilities and the current reachability/authentication model, but progressively disclose technical controls. No security bypass, mandatory setting removal or new backend scope is authorized by this clarification.

The new requirements supersede the former mandatory Tailscale-before-onboarding flow. Previously checked tasks affected by that flow have been reopened; prior tests do not prove the revised behavior. Read-only board discovery succeeded through SSH; no networking or installed software was changed during replanning. UDC reports configured, but actual host input still needs acceptance; no USB UVC capture is currently enumerated, so video hardware acceptance remains open.
