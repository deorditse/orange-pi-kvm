# Execution evidence — approved revised onboarding/update scope

## Authorization

The user approved implementation and consolidated delivery with «приступай» after receiving the complete strict-validated revised proposal, design, tasks and seven capability specs. This covers implementation, tests, commit/push, deployment and archive only after all acceptance criteria pass.

## Recovered-board baseline (2026-12-05 UTC)

Read-only SSH inspection of `orangepi@192.168.0.162`:

- Debian 11 / Orange Pi 1.0.0 Bullseye, ARM64; kernel `6.1.31-sun50iw9`; Python `3.9.2`; NetworkManager `1.30.6`.
- `wlan0` connected through the manual recovery profile `resume-wifi`, IPv4 `192.168.0.162/24`, infrastructure mode.
- `ssh`, `opikvm`, `opikvm-video`, `opikvm-gadget`, and `tailscaled` active; `opikvm-network` inactive. Watchdog remains disabled during initial preparation.
- HTTPS loopback returns `401` without credentials (not `502`); HTTP outside the setup subnet returns `403` by design.
- UDC `musb-hdrc.5.auto` reports `configured`; `/dev/hidg0` and `/dev/hidg1` exist. Real host-received input is NOT yet verified.
- `lsusb` and `lsusb -t` enumerate only root hubs. `v4l2-ctl --list-devices` reports only Cedrus (`/dev/video0`, `/dev/media0`) with ST12/NV12. USB UVC HDMI capture is NOT detected. Do not equate the platform codec with HDMI input.
- Device source checkout before deployment: `3ba4cce2f5cf273b1d0edbb9d2c40db2df29fd46`.
- Broad passwordless sudo and direct privileged helper execution are unavailable to SSH user `orangepi`. Deployment requires an unavoidable local privileged authorization; no password is requested in chat.

## Network regression reproduction and fix

The prior loop uses onboarding completeness to force AP even while manual Wi-Fi is connected; it also treats only `opikvm-client` plus Internet `full` as healthy. The replacement watchdog preserves any usable infrastructure LAN, never requires Tailscale/Internet for local access, bounds saved-client attempts, and leaves a recovery AP stable until explicit connect or reboot.

Red: new watchdog tests failed because the safe testable watchdog did not exist. New adapter tests failed for missing LAN readiness and saved-infrastructure enumeration. Green: 12 network/watchdog tests pass. A read-only adapter probe executed on the actual board's Python 3.9/NM 1.30.6 and reported `usable_lan=True` for `resume-wifi`, with three saved infrastructure profiles. No connection was changed by this probe.

## Video-worker defects reproduced

A real Unix-socket viewer-disconnect test timed out with the old `wait_closed()`-only handler; the handler did not close when its reader reached EOF. After reading EOF and closing the writer, the test passes. A second red test proved immediate ffmpeg EOF caused respawn without a delay. A restart backoff makes it pass. Both worker tests pass; these component tests do NOT prove physical HDMI capture or latency.

## Pending acceptance

Backend provisioning, UI, staged updater integration, final full suite, independent review, pushed/deployed SHA verification, privileged deployment, real AP association/DHCP, first-boot/recovery timing, tailnet browser access, real keyboard/mouse actions, capture frames and video latency remain pending until separate evidence is recorded below. No hardware-gated task is implied complete by a unit test.

## Integration and review follow-up

- Parent execution of the first combined implementation: 108 Python tests and 15 Node DOM-boundary tests passed. A real Chromium session opened the local HTTPS LAN bootstrap page; the bootstrap form was visible, ordinary setup form hidden, no input WebSocket started, and no horizontal overflow was observed. This was a disposable local smoke server, not the board; it was stopped after inspection.
- The first board snapshot exposed Pydantic's Python 3.9 evaluation failure for `str | None` in API models. Those model fields now use `Optional[str]`; all 18 API tests then passed on actual board Python 3.9.2. A missing `web/` directory in an intermediate test archive caused three FileResponse test errors; packaging was corrected, not disguised as an application failure.
- Independent read-only reviewers rejected missing HID WebSocket Origin validation, root updater child-Python CWD/module hijacking, and slow-drip HTTP exceeding the absolute health deadline. Each has a named remediation task and negative fixture; no commit/push/deployment is claimed until fresh acceptance review passes.
- Parent red/green fixes reject foreign/missing browser Origin, revoke control after credential replacement, release old input before admitting the next controller, wait briefly for a watchdog lock instead of immediately discarding an accepted handoff, grant DHCP a bounded grace period, recognize generated Wi-Fi profiles, and display manually connected LAN as ready.
- Proxy trust integration is tested: Uvicorn preserves the real socket peer (`proxy_headers=False`); nginx overwrites X-Real-IP and X-Forwarded-Proto.
- The video settings environment is migrated into root-owned `/etc/opikvm/runtime.env`, with the legacy path as an alias. The web sandbox permits root-helper writes to the directory rather than attempting atomic replacement of a file-level bind mount. Diagnostics no longer dump raw logs/process arguments; a sentinel-secret command fixture proved the old leak and the revised output excludes it. Reset/removal identifies generated project profiles without deleting `resume-wifi`.
- The explicit installer now stages a clean committed SHA at its final venv path and journals platform/environment/enable-link changes. Parent reproduced and fixed the same caller-CWD module lookup class in installer subprocess preparation; the real malicious-cwd fixture and all 19 installer tests pass.
- Combined predeployment test snapshot `/home/orangepi/opikvm-tests.jHWjMUxy` ran **144 Python tests successfully on the actual ARM board's Python 3.9.2**, in 171.160 seconds. Shell syntax checks also passed. This is a user-owned test snapshot, NOT installation of that source into the active appliance.
- Node DOM-boundary suite currently has 16 passing tests. Rendered-browser coverage remains limited to the public bootstrap smoke; no actual HID input/capture frames or remote Tailscale browser success is implied.
- Original `systemd-analyze verify` before installation reports missing `/usr/local/sbin/opikvm-update`, as expected for a not-yet-installed runner. Final installed-unit validation and real sudo sandbox execution remain mandatory deployment gates. A separate inherited Plymouth warning belongs to the distribution, not the project.
- A persistent SSH PTY was opened for the user's unavoidable sudo authorization; no password was requested or entered through chat. The request remains at its password prompt until the user completes it.

## Latest predeployment snapshot and remaining consent gates

- The status-line/header deadline gap was reproduced independently. The final health implementation uses `http.client.HTTPConnection` to loopback, with the socket deadline armed before sending the request or reading status/headers/body; cleanup closes the transport and cancels/joins the timer. Fresh independent verification remains a separate gate.
- A real Git-archive fixture found non-executable Tailscale/reset shell entrypoints. Their executable bits were corrected, with a permanent test covering every directly executed release service entrypoint plus the documented reset command.
- Snapshot `/home/orangepi/opikvm-tests.yPacLSuM` passed **146 Python tests on Python 3.9.2**, 172.791 seconds; the same source passed 146 locally and 16 Node tests. Local and remote archive SHA256 both matched `dd9ed1d21393c5d8b5d8012bace13652e6ad56ecab1d558d359f0fe36b424bdf`. These are test-artifact checksums, NOT Git/deployment identities.
- A subsequent targeted fix rejects factory credentials when a home LAN happens to use `192.168.4.0/24` but the real setup AP is inactive. The new red fixture previously got HTTP 200; it now gets 403. All **22 API tests** then passed both locally and on the board. The prior 146-test archive was amended only in its user-owned test snapshot for this targeted run; no active service files were changed.
- Backend acceptance reported no concrete security/logic defects but withheld a pass because a supplemental Origin/IPv6/idle-session probe's approval prompt was withdrawn before execution. The tool explicitly prohibited retry without consent. A dedicated user clarification timed out unanswered, so that supplemental probe has NOT been retried through another tool or hidden in another test.
- Commit/push/deployment and real hardware gates remain pending. The sudo PTY is waiting for user entry; no password has been supplied through chat or tools. Do not equate copied test snapshots with appliance deployment.
- Fresh independent installer acceptance passed: no security concerns or logic errors; all 20 real installer fixtures, seven source-contract tests, shell syntax and whitespace gates passed. The reviewer verified executable archive entrypoints and requires their mode bits in the final commit. This does not claim Linux service activation or sudo-helper sandbox verification.
- Fresh independent updater acceptance passed: no security concerns or logic errors. All 34 updater tests passed, including CWD isolation and restored-health rollback. Separate real-loopback probes rejected header/status-line/body/chunked slow-drips under a 0.1-second deadline at approximately 0.105–0.111 seconds, accepted healthy responses and rejected malformed JSON. Sockets, timers and server threads were verified cleaned up. No withdrawn backend probe was executed by that review.
- After the final setup-network authentication regression fix, the current local tree passed **147 Python tests**, **16 Node tests**, Python compilation, JavaScript syntax, whitespace and strict OpenSpec validation. Board results remain the separately recorded 146-test snapshot plus the subsequent 22-API-test run; they are overlapping runs and must not be added into one claimed board total.

## First live installation and systemd correction

- The user entered sudo credentials in a real macOS Terminal window, not the read-only Hermes output pane. The initial installer prepared SHA `2ab4ae5e3ddbcfd35d0d7cffdaa886731621c594` and rolled back activation. Reading that exact window's history confirmed the failure; unrelated terminal windows are not installation evidence.
- A console-authorized diagnostic exposed the cause: the updater correctly rejected group-writable `/usr` and `/usr/bin` (root:root 0775 on the vendor image), ancestors of the venv's system Python target. Restoring those two directories to 0755 preserved the strict trust check. The standard installer runtime activation then succeeded without another package installation or reboot.
- Readback: `/opt/orange-pi-kvm` points to the exact 2ab4ae5 release; loopback health returns `{"status":"ok"}`; LAN HTTPS `/` returns 200 with bootstrap available; default 123/123 over LAN returns 403; remote unauthenticated `/healthz` returns 401. Original `resume-wifi` remains connected at 192.168.0.162.
- All five opikvm runtime units, SSH and tailscaled are active; update/recovery boot units are enabled. sudoers parses successfully. Installed unit verification emits only an inherited distribution Plymouth KillMode=none warning. Outside the web sandbox, the allowlisted transaction-latest helper returns idle.
- A real systemd transient sandbox reproduced failure of sudo under RestrictSUIDSGID=true, and the actual web process has kernel NoNewPrivs=1 despite systemctl reporting configured NoNewPrivileges=no. The board's own systemd 247 manual confirms the implicit override from the six web hardening flags. A narrow web-unit correction preserves the unprivileged UID, filesystem/cgroup isolation and command allowlist while removing only incompatible implicit-NoNewPrivileges flags. Its permanent parser regression went red then green. The real corrected transient sandbox returned idle with exit 0. Full local suite now passes 148 Python and 16 Node tests; deployed main-process verification remains open until the corrected unit is delivered.
- First actual updater check returned offline. A separate credential-free HTTPS Git probe proved this is authentication, not Wi-Fi failure: GitHub requires a username. Authenticated repository metadata confirms visibility PRIVATE. No GitHub token was read/copied and repository visibility was not changed. The user choice between private read-only access and public distribution timed out unanswered; automatic repository access remains blocked.
