# Tasks

## 1. Baseline and Configuration Model

- [x] 1.1 Record local and Orange Pi OS, kernel, NetworkManager, Wi-Fi interface, UDC, video-device, and service baseline; verify the commands complete without printing secrets
- [ ] 1.2 Reverify appliance state and atomic password-hash storage against revised factory defaults, optional login replacement and legacy/custom-account migration; preserve prior evidence but do not treat it as acceptance of the revised first-login policy
- [x] 1.3 Extend runtime settings for setup address, network timeouts, video options, helper path, and state path; verify configuration tests cover valid and invalid boundaries

## 2. Wi-Fi Onboarding and Recovery

- [x] 2.1 Add a structured `nmcli` adapter using argument arrays and redacted errors; verify tests cover device discovery, escaped SSIDs, scanning, active client/setup state, and unavailable NetworkManager
- [x] 2.2 Implement setup-profile creation for `OrangePi-KVM-Setup` / `12345678` / `192.168.4.1/24`; verify generated `nmcli` arguments and idempotent behavior in tests
- [ ] 2.3 Implement the client-connect watchdog and fallback state machine; verify tests prove setup restoration after failed activation and the configured deadline is at most 90 seconds
- [x] 2.4 Add the local network reset/setup command; verify it targets only project-owned profiles/state and never prints saved secrets
- [ ] 2.5 Reconcile setup APIs with local-only first login, mandatory password replacement, optional privileged recovery and later asynchronous network handoff; verify atomic credentials, durable results, preserved connectivity and rejection of spoofed proxy identity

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
- [ ] 5.4 Replace the first-run token/settings form with login and mandatory password-only replacement plus optional login change; keep Wi-Fi, hostname and both Tailscale methods in later settings and verify browser/API success and recoverable errors
- [ ] 5.5 Add KVM fullscreen, video controls, expanded component status, confirmations, and release-all behavior; verify DOM/browser tests cover fullscreen exit, pointer-lock exit, and management controls

## 6. Service and Installer Integration

- [ ] 6.1 Add separate systemd units for network/setup, video, web, gadget, and Tailscale coordination with explicit ordering and restart policies; verify `systemd-analyze verify` succeeds on all units
- [x] 6.2 Install a port-80 setup path without running the web app as root; verify the selected socket/proxy/capability configuration serves `192.168.4.1` and grants no unrestricted privilege to Python
- [ ] 6.3 Rewrite the clean-system installer to preflight Linux 6.1+, NetworkManager, Wi-Fi, configfs/libcomposite, UDC, dependencies, users/groups, secret directories, sudoers/helper, profiles, and services; verify shell syntax and disposable fixture tests
- [ ] 6.4 Update diagnostics to report hardware, network, Tailscale, and service state with redaction; verify fixture secrets never appear in output
- [ ] 6.5 Update uninstall to remove project-owned units, files, rules, and setup profiles while preserving unrelated NetworkManager and Tailscale state; verify disposable fixture tests
- [ ] 6.6 Update README with revised AP/HTTPS-LAN first login, mandatory password replacement, optional login change, first-claim risk, optional privileged recovery, wiring, Tailscale, reset, diagnostics, updates and uninstall; verify every documented command and URL

## 7. Automated Verification

- [ ] 7.1 Rerun the complete Python and Node suites against the first-login/session revision and verify all tests pass without secret leakage; prior 148/35 results are baseline evidence, not revised-policy acceptance
- [ ] 7.2 Run shell syntax checks, systemd verification, Python compilation, and static repository secret/public-exposure checks; verify every gate passes
- [x] 7.3 Run strict OpenSpec validation and verify proposal, seven capability specs, design, and tasks are complete and consistent with execution evidence

## 8. Orange Pi Hardware Acceptance

- [ ] 8.1 Deploy to `orangepi@orangepizero2w` only after capturing a recoverable baseline; verify install completes on the actual OS/kernel without claiming unsupported prerequisites
- [ ] 8.2 Reboot without saved Wi-Fi and measure that `OrangePi-KVM-Setup` and `http://192.168.4.1/` are available within 90 seconds
- [ ] 8.3 Verify AP/HTTPS-LAN factory login, blocked control before password replacement, retained or optionally changed login, defaults rejected afterward and persistence across reboot without Tailscale; keep resume-wifi and hostname unchanged and retain AP until an explicitly selected client network is proven usable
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
- [ ] 10.2 Verify revised local factory login and restricted 10-minute password-change sessions, rate limits, atomic one-winner replacement and post-replacement rejection; retain expiry/reuse/redaction checks for optional console recovery, which is no longer the ordinary entry path
- [ ] 10.3 Build the unified authenticated connection wizard before operational settings: visible Wi-Fi list/password, required Tailscale and server connection verification; verify saved connections can be retained without repeated credential submission and recovery remains available
- [ ] 10.4 Before hardware AP testing arm a timed rollback to resume-wifi; verify actual macOS RSN/CCMP association, DHCP, setup page and SSH recovery, recording results without claiming a unit test proves radio compatibility

## 11. Automatic Updates

- [x] 11.1 Refactor full installation into non-destructive initial/migration and staged application-update paths; verify fixture tests preserve env/settings/TLS/state/profiles and do not rerun apt, reset Wi-Fi or rebind HID for routine updates
- [x] 11.2 Implement root-owned configured main-source fetch and SHA validation with serialized locking; verify temporary Git-repository fixtures cover changed/unchanged revisions, invalid origin, dirty checkout, divergence/rewind, offline timeouts and concurrent triggers
- [x] 11.3 Implement staged immutable releases, bounded health checks, activation journal, prior release/platform-file rollback and interrupted-boot recovery; verify preparation failure, activation failure and interruption fixtures leave or restore the previous healthy version
- [ ] 11.4 Install boot check and nonblocking NetworkManager infrastructure-up trigger; verify systemd validation, no AP/tailnet self-trigger loop, reconnect check, unchanged-SHA no-op and offline nonfatal startup
- [ ] 11.5 Expose actual installed/available SHA and update outcomes in authenticated settings; verify API/browser tests, no secret exposure and persisted rollback status
- [ ] 11.6 On the board verify a controlled main-branch upgrade, unchanged-main no-op, offline startup, reconnect check and rollback; compare before/after settings fingerprints without printing secrets, and verify SSH remains reachable

## 12. Revised Delivery Evidence

- [ ] 12.1 Run independent security/logic review of first-login sessions/CSRF, networking, optional recovery, update trust/rollback and HID/video boundaries; remediate blockers and rerun relevant tests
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

## 15. Simple First Login and Mandatory Password Replacement

- [ ] 15.1 After revised approval, add RED/GREEN state/migration fixtures for fresh admin/12345678, exact legacy unfinished defaults, preserved custom configured/incomplete accounts, known weak completed passwords, corrupt state, reboot/update/reset and rollback-compatible completion flags; verify no implicit credential reset
- [ ] 15.2 Implement bounded opaque browser sessions and rate-limited login/session/logout with 10-minute restricted and 8-hour normal expiry; verify cookie flags, AP-only HTTP exception, actual LAN eligibility, tailnet/public rejection, trusted-proxy checks and no secrets in URLs/storage/logs
- [ ] 15.3 Gate every protected REST/stream/WebSocket/helper path on the current credential generation and password-replacement state; verify explicit Basic compatibility, cookie CSRF/origin rejection, immediate revocation/release and zero privileged calls before replacement
- [ ] 15.4 Add atomic password replacement with confirmation and optional login change; verify minimum/maximum policy, rejection of factory passwords, omitted login preserving admin, two concurrent claimants with exactly one winner, new normal session and stale-session denial
- [ ] 15.5 Replace token/hostname bootstrap UI with login/password screens followed by the required connection wizard; verify no hostname/SSID/Tailscale field on password replacement, no native Basic popup or input socket, useful errors and desktop/phone layouts
- [ ] 15.6 Reverify installer/updater migration and rollback before/after a credential commit, including a credential change during failed activation; use real disposable state fixtures to prove newly saved credentials are not overwritten or factory access revived, and preserve Wi-Fi/SSH/TLS/Tailscale state
- [ ] 15.7 Run full Python/Node/oldest-board-Python compatibility gates and independent security/logic acceptance of the new session protocol; fix every blocker and distinguish simulated UI from physical acceptance. Do not retry the separately withheld supplemental Origin/IPv6/idle-session probe under a different name
- [ ] 15.8 Update README/evidence in the authoritative Orange Pi Git checkout, commit/push from the board and deploy the exact tested application SHA after acceptance; read back active revision, served assets, health, Wi-Fi and SSH, and show the actual new login page. Do not choose or submit the user's final password; leave their real password choice to the browser. Archive only after all existing hardware/external gates are met

## 16. Simple Browser-Based Remote Access

- [x] 16.1 Add and observe failing native status tests, then derive this appliance's safe own HTTPS dashboard URL and device name; verify no peer, malformed, non-tailnet, credential-bearing or unavailable address becomes a link
- [x] 16.2 Add native RED/GREEN frontend tests for a contextual remote-setup action after usable Wi-Fi, primary browser authorization, advanced auth-key disclosure, readable connection states and retry; preserve LAN operation and authenticated request boundaries
- [ ] 16.3 Add native RED/GREEN frontend tests for own-device URL display, explicit open/copy/manual-copy fallback, stale-link removal and no automatic navigation/input acquisition; verify the ordinary remote-origin login opens the dashboard
- [x] 16.4 Add concise in-dashboard instructions for client-side Tailscale, official account authorization, saved panel credentials, bookmark/copy and local-certificate warning; verify desktop and phone layouts with clearly labelled UI fixtures
- [x] 16.5 Recheck full native Python/Node gates, static validation and independent security/logic acceptance; record real enrollment/client reachability separately and leave any operator-authorization or physical-hardware gates open
- [ ] 16.6 Update README/evidence in the authoritative Orange Pi checkout, commit/push the verified source and deploy only through the staged installer when privilege is available; read back the exact release/assets/services without changing Wi-Fi, HID roles or user credentials

- [x] 16.7 Remediate independent review: expose a normalized public own-address list covering top-level and Self IPs while preserving legacy ips semantics; verify a real backend-response/frontend integration fixture accepts the Self-only fallback without trusting peers
- [x] 16.8 Remediate independent review: prevent overlapping status refreshes within one auth session, preserve new-session ownership, and verify deferred success/error cleanup and subsequent polling without resurrecting stale remote links

## 17. Top-Menu Wi-Fi and Tailscale Status

- [x] 17.1 Under the user-approved combined wizard/header revision, add native backend RED/GREEN tests and additive nullable status fields for actual active Wi-Fi SSID and this appliance current tailnet name; verify manual profiles, setup AP, unavailable daemon, malformed data and no peer/browser identity fallback
- [x] 17.2 Add native frontend RED/GREEN tests and two compact authenticated header indicators visible on both screen and settings views; verify independent connected/pending/disconnected/unavailable labels and network names without exposing protected status before mandatory password replacement
- [x] 17.3 Verify stale-state clearing after refresh failures, logout and session replacement, safe text rendering of unusual names, independent Wi-Fi/Tailscale failures and no input/enrollment/network side effects; preserve existing single-flight status and safe own-link regressions
- [x] 17.4 Inspect clearly labelled desktop/phone UI fixtures with connected, disconnected, setup-AP, unknown and long-name cases; verify no horizontal overflow and distinguish fixture tailnet identity from real owner-authorized enrollment
- [ ] 17.5 Run full native Python/frontend and static gates plus independent review, update evidence, commit/push and deploy the exact tested SHA through the staged installer; verify active pointer, served assets, health and unchanged working Wi-Fi/SSH/credentials. Leave real connected-tailnet display and all other live acceptance gates open until actually verified

## 18. Required Sequential Connection Wizard — historical baseline; current first-stage flow is section 19

- [x] 18.1 Add native RED/GREEN tests and generation-bound server verification: fresh usable Wi-Fi/LAN and valid own Running Tailscale identity, Origin/CSRF, no client success flags, concurrent rotation, restart, and retained verified LAN after transient Tailscale loss
- [x] 18.2 Deny unverified non-setup API, Basic, stream and WebSocket operation before hardware/helper calls; verify all route aliases and preserve wizard/network recovery plus factory-password restrictions
- [x] 18.3 Implement and test one-step-at-a-time Wi-Fi selectable list/password → browser Tailscale → explicit check; keep saved connections, never show KVM/ordinary settings before verification, preserve auth-epoch and input-release safety
- [x] 18.4 Render actual updated assets in desktop/phone LOCAL UI fixtures for each step, failure/retry and verified operation; record no overflow and keep simulated/physical results separate
- [ ] 18.5 Run full native Python/frontend/static gates and independent security/logic review, fix blockers, update evidence, commit/push and staged-deploy the exact verified SHA, then independently read back active revision/assets/health/working Wi-Fi without claiming owner enrollment or hardware acceptance

- [x] 18.6 Close independent metadata review blockers with native RED/GREEN fixtures: Unicode/newline or unavailable display SSID must not discard separately observed infrastructure mode/readiness; AP header must use actual observed/configured identity and never mark a non-project AP as infrastructure-connected
- [x] 18.7 Preserve settings-view toolbar policy across status polls; align tailnet fallback sources with approved CurrentTailnet metadata; rerun affected/full native suites and fresh independent acceptance against final hashes. User explicitly renewed permission for the previously withdrawn frontend verification run; do not retry any separately withheld older supplemental probe

## 19. Complete First-Stage User Journey — revision 2026-12-07

Предыдущие выполненные пункты — история их собственных ревизий, не доказательство этого нового flow. Проверять только нижеуказанный первый этап; video/host-received HID остаются следующей итерацией. Отдельный незавершённый refactor сохранить, не публиковать как готовый продукт и reconcile-ить в рамках нужных security gates.

- [x] 19.1 После единого approve зафиксировать актуальные source/installed/published SHA, состояние Wi-Fi/SSH/Tailscale, local HTTPS и trust отдельно, preserved dirty work; уточнить hardware/management prerequisites без чтения credentials и сброса существующего аккаунта
- [ ] 19.2 Native RED→GREEN для boot/reconnect/recovery state machine: saved usable LAN, no usable Wi-Fi, connecting/DHCP deadline, loss during use, offline Internet при рабочей LAN, возврат stable AP ≤90с и отсутствие AP flapping
- [ ] 19.3 Обеспечить local management discovery после handoff: explicit installer/mDNS, фактически объявленное имя и observed IP fallback, инструкция до single-radio switch; проверить настоящее разрешение имени на Mac и после reboot, не считать выдуманный .local URL успехом
- [ ] 19.4 Реализовать узкий authenticated setup-only update lifecycle/API: root-owned job/progress, fixed helper actions, trusted main, coalescing/timeout/cleanup, phase/installed-SHA correlation и запрет factory/CSRF/Origin/stale-job/client-flag bypasses до любых side effects
- [ ] 19.5 Native/browser RED→GREEN для Wi-Fi → update → Tailscale → instructions/verify; actual update phases, unchanged/updated/failed/healthy-rollback, явное разрешённое продолжение текущей версии; active install/pending or failed recovery не обходятся; reload/web restart восстанавливает тот же job без секретов и update loops
- [ ] 19.6 Завершить Tailscale pending-attempt lifecycle: existing authorization reuse, single-flight/double-click/status-poll/reload tests, explicit expired/failed retry, Running+own valid IP server proof; воспроизвести реальный owner-login без speculative account/DNS/reset fixes и не записывать auth URLs в evidence
- [ ] 19.7 Сделать краткую инструкцию личного клиента с официальной установкой Tailscale/входом в тот же tailnet, отдельным panel login, copy/open собственного HTTPS address и явными TLS prerequisites; peer/malformed/stale addresses запрещены, переход никогда не захватывает input
- [ ] 19.8 Обновить route authority/inventory/checker и legacy fixtures только в необходимых seams; закрыть оставшиеся import/reference/registration checker bypasses, выполнить все negative fixtures с finally cleanup и подтвердить unchanged security/race assertions на Python 3.9
- [ ] 19.9 Выполнить полные native Python/frontend suites, syntax/modes/diff checks, phone/desktop LOCAL UI fixture и независимое review всего первого этапа; сохранить точные counts, source hashes и отдельный список ещё не принятых физических проверок
- [ ] 19.10 Commit/push и explicit staged deployment проверенного SHA с сохранением networks/accounts/Tailscale/TLS, readback pointer/release/services/assets/health/ordinary client TLS; перед radio tests независимо проверить timed rollback и резервный management/agent Internet путь
- [ ] 19.11 Принять реальные power-on/saved-network и no-Wi-Fi recovery/AP на устройстве, Mac association/DHCP/manual URL, успешный и намеренно ошибочный AP→Wi-Fi handoff и измеренный recovery ≤90с; существующий аккаунт не сбрасывать, clean factory first boot проверять только в отдельно согласованной тестовой среде
- [ ] 19.12 Принять реальный GitHub update/unchanged/resume flow на проверенной совместимой ревизии и видимые пользователю стадии; реальные disposable Git/venv/health fixtures для failed preparation/rollback/interruption отдельно от физических power-cut claims, без fabricated updater responses
- [ ] 19.13 Принять реальный owner enrollment, daemon Running/own address, инструкцию на личном устройстве и обычный browser login по выданному адресу из другой сети; SSH relay/loopback и curl -k не заменяют этот тест
- [ ] 19.14 После network loss/reconnect и перезагрузки подтвердить сохранение panel login/Wi-Fi/Tailscale identity, стабильную AP recovery и возвращение к рабочему wizard/management entry без ручных серверных команд
- [ ] 19.15 Сохранить матрицу real/fixture/not-accepted evidence, сверить последний опубликованный и установленный SHA после любых evidence commits, strict-validate и отметить первый этап завершённым только после всех его критериев; не архивировать весь широкий change и не переходить к physical video/HID до отдельного решения пользователя

- [ ] 19.16 Закрыть блокеры независимого review `deleg_15e8f614`: atomic helper/credential parent-directory writes в sandbox update/recovery; uncertain accepted enqueue сохраняет queued job ID; continuation/new check требуют confirmed inactive/no pending systemd job, включая unknown/missing observations; SDK проверяет terminal SHA/flag invariants. Native regression RED→GREEN и полный run `db9a7a535f82` пройдены, но fresh source acceptance и реальный root systemd namespace probe перед staged delivery ещё обязательны

- [x] 19.17 Закрыть конкретный observer/worker admission race из `deleg_4bb39a4c`: fixture получает настоящий BlockingIOError от удерживаемого observer flock, запускает реальный disposable Git worker, сохраняет queued ID и immediate coalescing второго worker. RED busy→GREEN unchanged воспроизведён; полный run `50fc6730e1e4`287/287 пройден; targeted fresh source acceptance `deleg_f7c55094` passed, hashes повторно сверены. Не является root namespace/deployment/hardware acceptance
- [ ] 19.18 Устранить блокирование input/video event loop синхронными status/network discovery/update observer calls: наблюдения выполняются вне event loop, после ожидания повторно проверяется актуальный credential/session generation до ответа или verification. Проверить scheduler responsiveness, существующие guards и полный native suite; не уменьшать параметры защиты паролей ради скорости тестов.
- [ ] 19.19 Закрыть находки полного native run 2026-12-19: сохранить HTTP409 для credential generation, сменившегося во время observation; проверять настоящий запуск staged pip, включая длинный-path shell trampoline; при отказе чтения FD игнорировать только независимо доказанно исчезнувший/завершённый task, сохранив fail-closed для живого, неизвестного и недоступного процесса. Добавить lifecycle regression tests и повторить native/full gates; не расширять права /proc и не снижать password protection.

## Revision Notes

The requested factory login and immediate password change materially supersede the old console-only LAN claim policy. After delivery of the validated artifacts the user explicitly approved implementation, tests, commit/push and installation with «приступай». Apply is now authorized for the combined revised scope; no repeated phase approvals are required. Historical completion/evidence for section 14 remains valid for the earlier UI delivery, not for the new authentication contract; affected state/verification gates are reopened above.

The earlier dashboard-only simplification preserved the then-approved reachability/authentication model and progressively disclosed technical controls; section 14 records that delivered checkpoint. It did not authorize the newly requested first-login security change, which is separately planned in section 15 and the revised artifacts above.

Section 16 records the earlier browser-first remote-access checkpoint. Its optional-enrollment everyday-screen entry is superseded for first use by section 18. The primary browser authorization, client-side Tailscale prerequisite, own-device link and no-SSH user journey remain required; credentials and network preservation remain unchanged.

The user then corrected the first-use journey to Wi-Fi selection/password → Tailscale → explicit connection verification, with no operational functionality beforehand, and approved implementation/delivery with «выполняй», renewed by «продолжай». Sections 17 and 18 are authorized together. Earlier optional-Tailscale/dashboard-after-password statements record superseded checkpoints, not the current first-use contract.

The new requirements supersede the former mandatory Tailscale-before-onboarding flow. Previously checked tasks affected by that flow have been reopened; prior tests do not prove the revised behavior. Read-only board discovery succeeded through SSH; no networking or installed software was changed during replanning. UDC reports configured, but actual host input still needs acceptance; no USB UVC capture is currently enumerated, so video hardware acceptance remains open.
