# Native Pi LOCAL UI fixture — browser QA

## Scope and verdict

Actual reviewed `web/index.html`, `web/app.js`, and `web/style.css` were served from the Orange Pi on a loopback-only fixture listener. The API responses and authenticated session were explicitly synthetic. A temporary development-only SSH forward allowed the local browser to reach this fixture; it is **not** the product remote-access path and is not external-network acceptance. No production service, credential, network, enrollment, video or HID action was invoked. The fixture and forward were stopped after testing.

**Result:** no blocking functional, horizontal-layout, console or unintended-input failure in the exercised UI fixture. One low-severity wording observation remains below. This report does not approve the installed version, backend-to-browser integration, actual owner login, certificate trust, radio recovery, hardware or external access.

## Exact layout matrix

CSS viewport widths: **320, 360, 430, 639, 640, 641, 1280** pixels, height950, device scale1. These are emulated browser widths, not physical phone-device results. The640px breakpoint is covered immediately below, at and above its boundary.

Scenarios: Wi-Fi selection; checking update; offline update with explicit continuation; failed rollback without continuation; Tailscale authorization; final instructions/server-verification action; verified screen entry.

**49 unique scenario/width cells** were collected and aggregated by their keys. Every cell had its pre-navigation error hook installed, zero console/unhandled errors, zero horizontal document/control overflow and zero input WebSocket constructions. Operational controls stayed hidden before verification. A failed rollback did not expose a continuation action. Full rows are in `layout-results.json`.

## Stateful behavior

- Offline-update continuation performed the synthetic update-status/continuation transition and reached the Tailscale step while ordinary control remained fenced.
- A deliberately injected synthetic409 verification failure kept the screen locked, displayed the error and re-enabled explicit retry. The following explicit retry reached verified screen entry without opening an input WebSocket.
- Settings remained active after a genuinely completed scheduled poll: completed status requests increased from1to2; capture/fullscreen stayed hidden, and no input socket appeared. This was not inferred from a fixed sleep shorter than the polling interval.
- `poll-proof.json` and `flow-results.json` preserve these separate observations. Do not sum their observations with layout cells or native unit-test totals.

## Low-severity observation

**UX wording:** during the wizard the header can show the control-channel label «Отключено» even while the independent Wi-Fi/Tailscale indicators show their actual synthetic connected state. It describes input-control ownership, but a novice may interpret it as device/network disconnection. This did not unlock controls or cause a functional failure. Consider clearer wording in a later bounded UI refinement; no production code was changed during this QA pass.

Other nonblocking suggestions from the separate source review (authorization-response no-store headers and retry-button wording) are not newly claimed browser findings here.

## Screenshots

- `update-checking-360.png` — narrow update stage.
- `verify-360.png` and `verify-1280.png` — final guide and own-address presentation.
- `settings-after-poll-1280.png` — settings after a completed scheduled refresh.

Every screenshot displays the explicit `LOCAL UI FIXTURE` network/device name. Addresses and session data are synthetic, not real enrollment outcomes.

## Independent gates still open

- Actual root systemd namespace atomic-write probe and staged installation of the exact accepted SHA.
- Real Avahi resolution, AP association/DHCP/handoff/recovery timing and separately safe power/network-loss acceptance.
- Owner browser enrollment and authenticated panel access from another network.
- Ordinary TLS trust: current preserved public certificate is self-signed without SAN. No certificate, client trust store or validation bypass was changed for this QA.
