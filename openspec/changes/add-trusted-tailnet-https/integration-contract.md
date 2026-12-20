# TLS integration contract (implementation coordination, approved behavior unchanged)

Authority: approved proposal/design/spec/tasks in this directory and approval.json. Source/tests execute only on /home/orangepi/orange-pi-kvm via strict IPv6 SSH. No worker may commit/push/deploy, invoke real tailscale cert, mutate live files/services/radio/accounts, or change Mac networking. Parent owns those stages.

## Owned surfaces

- Lifecycle worker: new src/opikvm/tls_lifecycle.py, scripts/opikvm-tls, systemd/opikvm-tls.service, systemd/opikvm-tls.timer, tests/test_tls_lifecycle.py only.
- Installer worker: scripts/install_runtime.py, systemd/opikvm-nginx.conf, tests/test_tls_installation.py only. Do not edit lifecycle files or existing generic tests without parent coordination.
- Application worker: new src/opikvm/tls_status.py, src/opikvm/tailscale.py, api/runtime.py/access.py/onboarding.py/common.py as needed, web/app.js/index.html/style.css, dedicated tests/test_tls_status.py and tests/test_tls_setup.py and tests/frontend_tls.test.cjs only. Parent handles legacy fixture adaptation/full-suite harness and any necessary boundary checker updates.

## Shared paths and wire schema

Approved exact domain: orangepizero2w.taila06ad9.ts.net. No new name auto-consent.

Root config: /etc/opikvm/tailnet-tls/config.json with {"version":1,"domain":"<approved exact own FQDN>","consent":true}. Install only through explicit root operator/installer option, no web sudo/action. Missing config is waiting, not enrollment/reset.

Root-only complete versions under /etc/opikvm/tailnet-tls/versions/<opaque-version>/; each version contains certificate, key and server.conf referring to its exact versioned pair. Optional active SNI include selected via one atomic symlink /etc/opikvm/tailnet-tls/enabled/current.conf -> exact version server.conf. Main nginx uses an empty-safe include glob /etc/opikvm/tailnet-tls/enabled/*.conf, preserving its original default/AP servers. Parent paths trusted/root-owned; app cannot write. No deletion/replacement of /etc/opikvm/tls.crt or .key.

Root standalone runner installation: /usr/local/lib/opikvm-tls/tls_lifecycle.py, called only by root-owned /usr/local/sbin/opikvm-tls through /usr/bin/python3 -I, analogous to updater wrapper. The lifecycle module is stdlib-only, Python3.9 compatible, with main() entrypoint, no imports from mutable checkout or current app venv.

Public status file: /var/lib/opikvm-tls/status.json, root-owned mode0644 under root-owned non-user-writable traversable state dir. Do not store keys, auth URLs or arbitrary tool stdout in it. Schema:

- version: integer1 (not bool)
- phase: controlled string; ready is the sole active/trusted value; waiting/failed/renewing allowed but not truthy readiness
- domain: approved exact FQDN
- fingerprint: lowercase64hex when ready
- not_after: Unix timestamp when ready
- activated_at: Unix timestamp when ready
- boot_id: current boot UUID when ready
- retry_at: optional bounded Unix timestamp for failure cooldown
- error: optional controlled safe code, no raw command output

Application reader must validate file/parents ownership and non-writability/no symlink escapes, schema, expiry, boot and daemon own domain. Fixture ownership can be mocked/injected only in tests, not weakened in production. Expose a derived additive tailscale.tls object {ready:bool, domain:valid-or-null, expires_at:timestamp-or-null, phase:controlled, error:controlled-or-null}; prefer trusted own FQDN only when ready, preserve own IPs as diagnostics. Missing/stale metadata never generates a ready link. Preserve existing auth/generation/input guards and verified-latch lifetime; do not introduce a broader persistence redesign.

Locks: existing outer /var/lib/opikvm-update/update.lock, then /run/opikvm-tls.lock. Reject pending /var/lib/opikvm-update/transaction.json or installer-transaction.json before activation. Do not acquire worker.lock or network lock. Installer already holds outer lock; never synchronously start a worker awaiting that lock. Arm TLS timer only after health; detached invocation later. Service/timer type handling must be correct in installer (timer is not .service).

Timer local eligibility every60s, randomized <=15s; worker total <=180s including lock wait; issuance failure cooldown>=3600s, renewal threshold30days. Plain status polls never write/enqueue. Preserve valid active pair on failed renewal. Boot identity must be reconciled by actual served-leaf readback before readiness.

Explicit installer integration should offer an approved-domain option on the actual activation operation, default absent: no inferred issuance consent for other nodes. Inspect existing CLI/class before implementing this option. Config changes are journaled; private versioned pairs remain independently coherent across app rollback. Do not weaken clean-source/staged or routine updater provenance checks.

## Evidence discipline

Use strict TDD vertical RED/GREEN on Pi. Keep test/output and changed-file hashes in each worker scratch, report exact paths. Real disposable openssl certificate fixtures are permitted; they are test-only, local and must never be presented as trusted public issuance. Do not run app or any real helper/service. No local Mac app/tests. Preserve existing dirty code and other workers' files. If tools deny/expire execution consent, stop and report rather than retrying through another tool.
