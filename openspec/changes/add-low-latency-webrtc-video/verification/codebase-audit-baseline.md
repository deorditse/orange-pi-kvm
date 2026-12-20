# Codebase audit — current baseline and release gates

Scope: audit and delivery requested by the owner; execution evidence for the existing approved changes. This report does not authorize a new architecture or replace their acceptance criteria.

## Repository and deployed identity

Fresh Git readback during the owner's audit request found all of these at `6779f833369e487e8c4f00e2f1bde714122e5795`:

- authoritative Pi checkout HEAD;
- GitHub `refs/heads/main`, independently read through Git transport and GitHub API;
- installed immutable `/opt/orange-pi-kvm` target.

The authoritative checkout has substantial uncommitted changes and new source/tests. Therefore GitHub and the installed appliance do **not** contain the latest working-source changes. The separate dirty Mac checkout is not the delivery source and must not be reset or overwritten.

## OpenSpec inventory

| Active change | Checked tasks | Open tasks | Audit disposition |
|---|---:|---:|---|
| `add-low-latency-webrtc-video` | 4 | 15 | Approved apply; implementation, reviews, live/performance and delivery gates open |
| `add-trusted-tailnet-https` | 3 | 20 | Existing approved work; source evidence does not establish current installed certificate/trust |
| `add-wifi-onboarding-and-safe-remote-access` | 41 | 68 | Preserve verified source history; reconcile remaining named hardware/network/update gates individually |
| `separate-onboarding-and-control-routes` | 8 | 9 | Physical split present; delivery/remaining acceptance are separate |
| `simplify-settings-and-state-routes` | 0 | 19 | Planning-only; do not silently implement URL/UX redesign as an audit fix |

These are observed checklist counts, not a coverage percentage or proof of implementation. No active change may be archived merely to tidy this inventory. The inventory found capability deltas under active changes, not completed canonical capability specifications.

## Historical source binding versus current source

The historical `ea5a94d5f096` run passed 327 Python and 131 frontend tests against 97 bound files. A fresh comparison found 93 of those file contents unchanged and four changed:

- `src/opikvm/video_worker.py`;
- `tests/test_video_worker.py`;
- `web/app.js`;
- `tests/frontend.test.cjs`.

Additional new files, including media primitives, adapter, SDP validator and `AGENTS.md`, are not covered by that historical snapshot. The worker files are actively undergoing approved remediation, so intermediate hashes are not release candidates. The current native test inventory contains 43 `test_*.py` modules.

## Outstanding release blockers

### Capture lifecycle / ownership

Independent review `deleg_2983a414` rejected worker `c17924...` and tests `b914...`:

1. Repeated cancellation during spawn/cleanup can leave the capture child running and can release the lock while a consumer/socket remains.
2. A delayed accepted callback can register a viewer after shutdown's handler snapshot.
3. Additional ownership hardening: a live same-user Unix listener without the new cooperative lock must not be blindly replaced; genuine stale sockets must remain recoverable.

Original negative results are preserved in `lifecycle-review-2983-rejection.json`. Permanent RED/GREEN fixtures and a fresh independent acceptance verdict are required; original green suites do not close these findings.

### Media provider HTTP parser

Independent review `deleg_c8418e52` rejected provider `fd48210f...` / tests `78546...`:

1. A malformed status such as `4040` can be reported as absence; `2000` or missing separators can be reported as successful acknowledgement.
2. Prohibited HTTP controls and VT/FF framing whitespace are accepted before/through broad normalization.

`http-review-c841-rejection.json` preserves the actual 84-case adversarial result, including unexpected acceptances. Raw syntax validation, bounded permitted OWS, permanent negative fixtures and fresh review are required. Malformed or uncertain upstream results must never be treated as independently confirmed closure.

### Integration and resource lifecycle

- The source protocol adapter and SDP validator are not application admission/session authority.
- Auth/Origin/CSRF/restricted/setup/generation gates and current owner binding must be exercised through the real routes.
- The approved latest raw feed, shared H264 encoder, active/idle peer revocation and no-viewer cleanup need integrated proof.
- A constrained real Chrome offer must pass the actual validator and adapter without hand-editing SDP. The earlier real H264 prototype is feasibility evidence, not proof of this new integration.
- ICE UDP or a Tailscale hostname alone does not establish a fresh no-DERP path or absence of the observed managed VPN underlay.

## Test and deployment truth

- The parent completed a 61-test targeted native run and a 136-test frontend run on their stated source snapshots. Neither overrides independent review rejection.
- Full native verification attempts were interrupted or explicitly stopped before remediation; no current completed full-suite pass is claimed.
- Fresh full native/frontend results must be bound to the final unchanged source manifest, including new files and executable modes.
- Literal weak-network matrix, stall/recovery/soak, physical HDMI/HID, least-privilege sandbox and transactional rollback remain named independent gates.
- Commit/push requires an accepted audited source set. Read back the exact remote SHA and matching CI if configured. Installation, if performed under the existing approved scope, requires immutable staging, real-TTY owner sudo where needed, rollback and exact installed/served-asset readbacks.
- Do not replace supported working video with an unaccepted strict-UDP path or label an uninstalled feature complete. Do not silently downgrade existing acceptance criteria to obtain a green checklist.

## Preserved exclusions

No OS/Python upgrade, public KVM/Funnel/port forwarding/relay, managed client VPN/route/DNS mutation, USB-role switching, credential/enrollment replacement, Gitea publication, read-only device-key widening, or unrelated dirty Mac modifications. Audit evidence must not contain credentials, raw SDP/ICE capabilities or actual HID payloads.
