# Execution evidence: backend route partition

## Approval

The user explicitly said **«приступай»** after delivery of the strict-valid proposal/design/tasks for `separate-onboarding-and-control-routes`. This is the consolidated implementation, verification, publication, staged deployment and conditional archive approval. It does not authorize account reset, new Tailscale enrollment, radio handoff or unrelated hardware acceptance.

Reviewed contract SHA-256:
- proposal.md: `96912378ed6b381240029b0283a90f72c606d5fbf1e0b56fd2c12c2430cf3980`
- design.md: `235a48f47a4695d01266b71b50a781fd98cf5d95768f0d1b32e15aca2f5b715a`
- tasks.md at approval: `6473902d449a8e6f33d5169fbd3e8006a5d36cbb57128e24ede30d04ad275c98`

## Baseline (task 1.1)

- Source HEAD and installed immutable release both `6779f833369e487e8c4f00e2f1bde714122e5795` at apply preflight.
- At preflight tracked source clean; only the four new planning files were untracked on Pi. Dirty workstation checkout preserved, no checkout/reset or source edits there.
- Native AST inventory independently verified 33 unique method/path registrations, including aliases and WebSocket. Full route inventory and 70 public source/test/platform-file hashes from committed baseline are in `verification/baseline.json`.
- Existing runtime entrypoint `opikvm.app:app` must remain. `/api/system/services` and `/api/system/service` are not real routes.
- Published main independently read back as the same baseline SHA. No committed GitHub Actions workflow exists in this revision; later API runs still require explicit head_sha lookup.
- SSH available; `sudo -n true` returned nonzero. This is a separate privilege prerequisite, not a network failure or permission to collect a password. Prepare install first; if still required, request sudo only in an actual verified SSH TTY when ready.

## Execution ownership

Implementation is delegated to a single owner (`deleg_8d873712`) for app.py, new api modules, three API test seams and new architecture/boundary tests. Parent owns this evidence, OpenSpec tasks, final independent review and delivery. Child may not commit, publish, deploy, invoke enrollment/radio mutations or inspect live credentials.

## Implementation and first bound native run

- The implementation child was interrupted before providing its summary. Partial work was preserved and independently inspected; interruption is not an acceptance result.
- Native saved RED: architecture tests ran 3 cases and failed on missing physical domains. A separate standalone control-router regression produced 22 expected failures before shared router admission was added.
- Extraction verification on Python 3.9.2 compares 62 existing functions/models after mechanical seam normalization. All 50 original API/auth/setup test methods (22/17/11) retain identical normalized class ASTs. No historical revision test was changed.
- `app.py` is now a 21-line composition root. All 33 method/path registrations, aliases and WebSocket retain their intended owners. A single shared runtime and shared access policy replace app-module globals.
- Saved targeted run: 59 tests OK; after final checker refinements its separate 3-test run was OK. These are provenance, not substitutes for a final bound suite.
- Parent full native run `12699fa691b1`: 248/248 tests, 26 isolated modules, zero skips, exit 0, 240.846 seconds; all 78 source hashes/modes unchanged during the run. Fresh frontend run: 119/119, zero failures/skips. Native syntax covers 51 Python files; shell syntax and `git diff --check` pass. Static literal-secret candidates are only four disposable test-password assignments, not live credentials.

## Outstanding checker remediation

Independent review `deleg_9537b433` returned `passed: false`, no application security concerns and three checker logic blockers, bound to candidate-manifest digest `7da7ddc99c44b752e4e7dcd5a3ecf567b86288f181d30ff36323f5684d6d5320`. It additionally reproduced onboarding-to-control imports, boolean/dict/getattr/qualified runtime copies, and inline/aliased route registration bypasses. Keyword path declarations were a nonblocking compatibility suggestion. See `verification/review-first.json`. These findings are inside the approved enforcement contract; third-context fixer `deleg_9b57fc16` owns only the checker and permanent fixtures, not product code or delivery.

The passing suite does NOT close adversarial acceptance. Parent falsified the actual checker on disposable native copies: qualified `import opikvm.app`, qualified/aliased sibling-router import, an aliased Pydantic BaseModel outside a domain, and a runtime client reference selected through a container were all incorrectly accepted. Every fixture was cleaned; the real source remained unchanged. These violate the existing checker contract, not the current runtime admission policy. See `verification/checker-probes-before-remediation.json`. Strengthen the checker and permanent RED/GREEN fixtures for the entire realistic equivalence class, then rerun the affected tests/full suite and obtain a fresh hash-bound review. No new behavior or account/network actions are authorized by this remediation.

## Pending gates

Adversarial checker acceptance, independent review, final post-remediation source binding, commit, publication, installation and post-install readback remain open. No source was committed, published or activated. The installed release is still the baseline SHA.

The prior onboarding change remains open. This refactor does not prove AP association/DHCP/recovery, successful Tailscale enrollment, external access, physical video or host-received HID.

## Foreground priority changed on 2026-12-07

The user now prioritizes the complete portable first-stage onboarding journey: boot/AP, Wi-Fi, visible software update, Tailscale, personal-client instructions and actual remote panel address, with repeatable recovery. Preserve the uncommitted domain split and partially remediated checker; do not publish, install or archive this standalone refactor as if it completes that journey. Its remaining work is parked and will be reconciled only as necessary under the reviewed revision of add-wifi-onboarding-and-safe-remote-access. Existing approvals are not evidence that the revised product acceptance has passed. No implementation worker remains active in this replanning step.
