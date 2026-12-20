# Delivery preparation — 2026-12-19

This is execution evidence, not deployment or full acceptance.

## Preserved baseline

- Authoritative existing source: `/home/orangepi/orange-pi-kvm`, dirty `main` at `6779f833369e487e8c4f00e2f1bde714122e5795`.
- Active release and published `main`: `6779f833369e487e8c4f00e2f1bde714122e5795` at the last independent readback.
- Isolated native candidate: `/home/orangepi/.cache/opikvm-dev/release-candidate-20261219T133345Z`.
- Original Mac working tree and the authoritative Pi working tree were not overwritten. Production services/network/accounts were not modified.
- Harmless native Terminal SSH TTY probe returned exit 0. No sudo authentication or installation was performed.

## Review remediation

1. Offload synchronous connection-status/update/discovery observations and video-device resolution from the application event loop. Recheck authorization/generation after awaits. Existing synchronous AP admission remains a known limitation; this does not claim that all authentication paths are nonblocking.
2. Reject an own-SNI/foreign-Host request when nginx Host selection falls back to the default TLS vhost. The fixed name matches the approved `tls_lifecycle.DOMAIN`; AP ACLs and local default certificate identity are unchanged by this source correction.
3. Durably publish `finalized: true` before installer journal deletion. Completed activation/rollback cleanup is not replayed as platform rollback during recovery. Once terminal publication starts, failures report uncertain finalization without beginning another rollback. An interrupted terminal publication may still yield a former pending record and conservative offline rollback; candidate retention across that uncertainty is not promised.

## Real test output

- Original remediation fixtures first reproduced event-loop blocking and journal loss; the old native nginx fixture had one test with two failing subtests.
- Final targeted native run: **11 tests, OK, 3.777 seconds** (`test_install_journal_durability`, `test_status_responsiveness`, `test_tls_nginx_proxy`).
- Fresh read-only source review `deleg_d1b9c08b` accepted the terminal-marker correction: P1 resolved within the documented contract, no new blocker found in that correction. This is source review, not root namespace, power-loss or deployment acceptance. Earlier review accepted the fixed-FQDN nginx correction and preservation of generation/session boundaries; existing synchronous AP admission remains explicitly outside the nonblocking-status claim.
- Local targeted final run: **10 tests, OK, 0.781 seconds** (journal and status fixtures only; not native nginx).
- All five active OpenSpec changes strictly validated; whitespace check passed.
- The first longer native snapshot run was explicitly interrupted because its journal correction was superseded: **313 completed tests before cancellation, zero failure markers observed, not a passed full gate**. Its Python exit was -2. That snapshot's frontend completed **136/136**. Source manifest remained unchanged during that interrupted run.
- The first completed full run for the terminal-marker snapshot executed **401 Python tests in 781.966 seconds**, with **3 failures and 1 error**; its frontend passed **136/136**. Two failures were changed HTTP401/409 behavior during concurrent credential replacement, one was a fixture assuming a short direct pip shebang, and the error was descriptor-access denial during an old writer's exit. This is a failed full gate, not acceptance.
- Followup fixes preserve the established HTTP409 generation-change contract, exercise the actual staged pip executable (including long-path trampolines), and tolerate a denied descriptor inspection only for an independently proved vanished/terminal process. Live/unknown/inaccessible process observations remain fail-closed; permissions and password protection are unchanged.
- Followup targeted native run: **11 tests, OK, 37.822 seconds**, including the exact previously failing tests, four new process-exit fixtures and the existing permission-denial fixture.
- Scoped read-only review `deleg_10c96891` accepted the generation/pip/process-exit corrections without a concrete blocker. Additional direct stat-denial/oversize negative fixtures were suggested as nonblocking followup; the frozen candidate already fails closed for those observations. No source changes were made in response while the complete run is active.
- The fresh complete followup run in `release-gates-20261219T133345Z-native-fixes` finished with **all gates passed**: Python exit0 (794.304 seconds), frontend **136/136** with zero skips, JavaScript syntax exit0 and whitespace exit0. Its 107-file content/mode manifest was unchanged before/after: `9c3a15ee05039793d0f8de5823d63c658b6c69114881d1bd109089c8d091636b`. The precise Python test count was not separately reread in this notification turn; do not infer it from another snapshot's count.
- A followup command intended to independently reread the result and compare the local manifest was blocked by the unattended-command gate. It was not retried through another mechanism. A user-presence question for the remaining delivery/sudo handoff timed out unanswered. Publication and installation remain unexecuted.
- Two binary AppleDouble companions introduced by transport were positively identified after the frozen run, removed from the isolated native candidate, and excluded from publication. Subsequent transfer disables macOS metadata and xattrs. All 77 actual Python source files compiled on native Python; initial blanket compilation including AppleDouble files was not a passed gate. Source systemd verification still reports the not-yet-installed TLS runner, so installed-unit verification remains open.

## Human-present delivery continuation

The owner asked why delivery had stopped and the permitted execution context resumed. Independently recomputed local 107-file content/mode binding exactly matched the passed native snapshot. Direct native result/log readback confirmed **405 tests, OK** and **136/136 frontend**. The previously blocked rendered UI gate then ran successfully: **21/21 TLS-state/width cells**, no observed page errors, overflow or clipped controls; a real scheduled settings poll completed without mutation/media/input requests. Evidence is in `ui-fixture-20261219/`. These facts supersede the earlier pending local-binding/UI status; the original blocked actions were not silently treated as completed.

Publication and actual installed/root/TLS/browser/physical acceptance are still distinct. No current-source claim below converts synthetic UI into real user-journey acceptance.

Pre-commit inspection included untracked files, unlike the earlier unstaged whitespace gate. It reported one pre-existing cosmetic blank line at EOF in `src/opikvm/media_policy.py:93`, already present in the independently reviewed and native-tested source binding. No runtime source was changed merely to remove this cosmetic warning; the warning is not represented as a clean staged whitespace result.

## Remaining delivery gates

- Full native/frontend, independent final local/native source binding, rendered UI fixtures and scoped source reviews are complete. Publication and installed acceptance remain pending; this does not accept the unwired future media stack or the older changes' other open criteria.
- Real root systemd namespace atomic-write probe under the pinned updater/recovery policies, then immutable staged installation with owner sudo entry in a verified real SSH TTY.
- Actual approved own-FQDN certificate activation, ordinary client TLS and authenticated browser journey. Avahi discovery prerequisite was not active at the latest read-only check.
- Actual authenticated client UI remains an installed acceptance gate; synthetic current-source fixture acceptance above does not replace it.
- The source contains media groundwork but no wired production WebRTC pipeline. Do not describe this candidate as completed strict-direct UDP acceleration.
- Physical video/HID, radio recovery, weak-network matrix and other named acceptance criteria remain open. No archive is authorized by partial evidence alone.
