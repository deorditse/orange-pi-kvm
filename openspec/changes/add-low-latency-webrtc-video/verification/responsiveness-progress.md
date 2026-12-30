# Responsiveness execution evidence

## Baselines

- Freshly fetched published `origin/main`: `39966725caaddf6f82d9256bd9c7bd8e59a86e7d`.
- Active installed pointer independently read through verified IPv6 SSH: `/opt/opikvm-releases/39966725caaddf6f82d9256bd9c7bd8e59a86e7d`.
- Implementation is in an isolated worktree. Original dirty Mac and Pi checkouts remain untouched. Older read-only audit of the Mac monolithic source is not the installed code: current `api/common.py` / `api/access.py` already offload status observation and `web/app.js` already batches relative motion over 4 ms. Remaining input/HID/media risks need tests against this newer baseline.

## Native baseline test result and runner correction

The frozen Git-history-preserving baseline clone on the board completed 580 unique Python test cases in 828.709 seconds on Python 3.9.2, with one failure and no errors or skips. Exact original output/inventory is retained in `native-baseline-results.json`; this is not an all-green run.

The sole failing case was `test_handoff_fsm.HandoffFSMTests.test_real_interrupted_running_worker_reopens_at_strict_status_boundary`: its child exited 1 rather than fixture exit 23. The disposable inventory runner inserted `src` into the parent's `sys.path` but omitted the repository's documented `PYTHONPATH=src` environment for spawned children.

A discriminating rerun against the unchanged native baseline with the documented environment returned exit 0:

```text
cd /home/orangepi/.cache/opikvm-dev/responsiveness-baseline-3996672
PYTHONPATH=src:tests PYTHONDONTWRITEBYTECODE=1 /opt/orange-pi-kvm/.venv/bin/python -B -m unittest test_handoff_fsm.HandoffFSMTests.test_real_interrupted_running_worker_reopens_at_strict_status_boundary -v
Ran 1 test in 1.990s — OK
```

Only the disposable runner was corrected to propagate the source path. No production or retained test assertions were changed for this harness error. Do not combine the two runs into an invented 581-case or all-green baseline. The candidate still requires its own complete source-bound native run with the corrected environment.

## macOS baseline limitations

The archive-only macOS Python baseline was incomplete at its 600-second deadline. It lacked Git history required by historical-release fixtures and encountered Linux/nginx/TLS-environment failures. No completion count or green suite is claimed. No matching runner remained after the timeout. The native clone retains Git history and is the acceptance runtime.

The frozen macOS frontend baseline completed 136 cases: 135 passed, one existing TLS producer-projection case failed. Its native dependency/trust environment differs; retain it as a non-green local baseline and test the final candidate on the actual native runtime. Do not weaken TLS validation to make this fixture green.

## Reachability and installation boundary

- Existing services `opikvm`, `opikvm-video`, nginx and network are active; gadget is active/exited. Loopback health responds `status: ok`.
- Board `wlan0` is `192.168.0.162/24`. Board-self HTTPS `/` and `/app.js` return HTTP 200 in an explicitly unverified TLS diagnostic. Ordinary certificate verification rejects the self-signed LAN certificate. This is server reachability, not trusted ordinary-browser acceptance.
- The current Mac route for `192.168.0.162` selects `en0` via `10.20.0.1`; both system and environment curl time out at TCP connection. No route or VPN mutation was made.
- Browser harness timed out and could not read the user's Chrome profile; it supplied no browser-document acceptance evidence.
- Existing strict-host-key IPv6 Tailscale SSH works. Noninteractive sudo explicitly reports that a password is required. No installation/activation has been attempted.

## Integrated candidate source gate

The implementation handoffs completed. Parent integration found and corrected a necessary cross-layer gap: the new ten-second input idle deadline requires browser liveness. Three browser regressions failed before adding an epoch/channel-bound two-second no-op heartbeat; all three then passed. Heartbeats never acquire control, write HID or survive departure/hidden/auth replacement, and use the same bounded input transport admission.

Two additional causal regressions demonstrated that onboarding logout release and Wi-Fi scan still blocked the event loop. They failed before changes and passed after sharing the cancellation-safe `hid_async.run_hid` worker with lifecycle releases and offloading scan with an authority recheck. The existing worker was moved from control into the shared adapter without changing its cancellation contract; retained cancellation tests were rerun.

Post-integration selected backend gate: 82 tests, exit 0. Full local frontend gate using the actual profile scratch as TMPDIR: 165 tests, exit 0, no failures or skips. The earlier macOS TLS projection failure was isolated to the default `/var` symlink fixture ancestry, not a production TLS change; no TLS assertions or implementation were weakened.

Staged code/test source snapshot: Git tree `017db024d4b8117cc9ddf9de28e29ce21d3178e7` (a tree, NOT a committed/published release). Its Git archive SHA256 `fd1aa4a72ca1e6f126aead02a99ae5983cf25c10036f4910a9551a76c7fc7d25` matched independently on the board. The native candidate is a disposable clone retaining baseline Git history plus this exact archive, not the live application or authoritative dirty checkout.

Native frontend run on that candidate, Node v22.23.5: 165 tests passed, zero failures/cancelled/skips, exit 0. The Python3.9.2 full gate completed: 628 unique cases, no failures/errors/skips, source unchanged, exit0; exact result in `native-candidate-017db024-results.json`. This snapshot was independently rejected for AUTH-QUEUE-1 despite its green retained suite; it is not the final accepted candidate. Implementation-agent evidence is retained under explicitly initial names because parent integration changed some of their source bindings.

The new adaptation controller is advisory only. Protected production WebRTC signalling, encoder/controller wiring, media-session revocation, provider installation and actual weak-network/browser acceptance are still missing. Do not equate safe incremental legacy improvements with completing this full change.

## Remaining delivery gates

Full WebRTC implementation, publication, immutable activation and requested post-install authenticated-client verification remain separate gates. The incremental source gate is now accepted as recorded below. The change remains open; no new WebRTC default or physical HID/weak-network acceptance is claimed.

## AUTH-QUEUE-1 remediation and refreshed reachability

Third-context fix: `api/control.py` revalidates the captured authority at actual executor admission for all three operational mutations and both provisioning paths, retaining existing post-await and successful credential-commit semantics. Nine permanent gated-executor regressions were added in `test_control_worker_authority.py`. Both the original independently failing fixture and permanent regressions were causally RED then GREEN; the fixer completed 157 unique affected checks without failures/errors/skips. See `auth-queue-1-affected-results.json` for its source binding, not a claim of full native acceptance.

Accepted code/test tree: `d5cd5495c78bcce361ff1069bbb7c6260b81a302`; archive SHA256 `2dcd789d33638b8e5fd8a1172b3f7e8bb52419a4a804d6dba260f224c1dfb335`, independently matched after transfer. Only control implementation and the new authority tests differ from the previously frozen source. Complete native Python3.9.2 gate: 637 unique tests, zero failures/errors/skips, exit0, full source unchanged. Native Node22 frontend gate rerun on this final snapshot: 165 passed, zero failures/cancelled/skips, exit0. Parent comparison verified all124 governed source files' inventory, contents and modes against both native manifest and local index. Input review independently closed AUTH-QUEUE-1 and accepted the unchanged surrounding graph; media review completed its formerly blocked execution and accepted its scope with80 unique cases plus explicitly separate stress invocations. Exact records: `input-review-d5cd5495.json`, `media-review-d5cd5495.json`, `native-candidate-d5cd5495-results.json`, `responsiveness-source-acceptance.json`. Publication and installed verification are not implied by this source acceptance.

Fresh client observation after the connection interruption: the route for `100.88.127.40` now selects `utun4` without agent client-network mutation. Ordinary own-FQDN HTTPS `/` and `/app.js` return200 at the IPv4, verification0, no DNS override or insecure flag. A real fresh browser also loaded `Orange Pi KVM` and its login form at the same origin without a certificate warning. This is public-shell access, not authenticated HID/video acceptance: user-profile cookies were unavailable and no matching-origin credential existed in the vault. Raw-IP HTTPS still uses its separate self-signed default certificate. Deferred client-route planning was preserved outside active OpenSpec changes; no new route approval is necessary for this no-op observation, and no claim of persistent routing repair is made.
