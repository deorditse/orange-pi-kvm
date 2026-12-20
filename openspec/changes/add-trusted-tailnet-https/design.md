# Design

## Context

Read-only discovery on 13 December 2026 confirmed Tailscale 1.94.2, Running, MagicDNS enabled, an own Self.DNSName and a matching CertDomains entry. The approval target is `orangepizero2w.taila06ad9.ts.net`; this is an observed name, not a guessed hostname. CertDomains does not prove issuance or served trust.

The deployed `/etc/nginx/sites-available/opikvm` matches source `systemd/opikvm-nginx.conf`: AP-only HTTP on 80, default TLS on 443 with `/etc/opikvm/tls.crt` and `.key`, proxy to 127.0.0.1:8000, overwritten peer/protocol headers and WebSocket upgrade. Source `tailscale.py` currently prefers an own IPv4 URL over DNS; browser code already validates DNS ownership. Tailscale Serve has no configuration. Maintenance SSH works over own tailnet IPv6, not currently over IPv4. No inference about the IPv4 root cause is made.

See proposal.md for motivation and specs/trusted-management-https/spec.md for the contract.

### Observed client routing prerequisite

The current Mac resolves the approved FQDN only to the own IPv4 address. A normal FQDN request times out before TLS (curl28). The IPv4 route selects en0 via10.20.0.1, while the own IPv6 route selects utun6. The routing table contains an unscoped 100.64/10 route via en0 and a scoped route for that prefix on utun6. This is a concrete client routing conflict, not evidence that the Pi is offline. Forcing only the diagnostic request to the own IPv6 reaches nginx and fails ordinary trust with curl60. That forced-resolution probe is not normal DNS/client acceptance.

Certificate issuance alone will not repair the client route. No route, VPN, DNS or proxy setting was modified. Do not remove broad routes or disable another VPN speculatively; a client-network mutation requires its own explicit bounded consent and verified recovery. Real-client acceptance remains pending until normal DNS traffic actually reaches the Pi.

### Reachability matrix

| Mode | Browser origin | Credentials and authority |
|---|---|---|
| Setup AP | existing AP HTTP origin | existing first-claim/setup policy, authenticated setup only before verification |
| Working LAN | observed LAN HTTPS origin, original local certificate | existing first-claim policy where permitted; custom panel login; normal operational gates retained |
| Own tailnet IP | existing default HTTPS origin, original local certificate | custom panel login, no tailnet factory claim; not described as public-CA trusted |
| Approved full tailnet hostname | additional SNI HTTPS origin with public certificate | custom panel login, setup-only before verification, same-origin operational requests after verification |
| No remote TLS/Tailscale | usable LAN/AP retained | no forced radio change, credential reset or automatic insecure remote redirect |

## Goals / Non-Goals

**Goals:** ordinary client trust for the exact own tailnet FQDN; preserve local paths and certificate identity; durable safe renewal; preserve authenticated same-origin operation and existing setup fences.

**Non-Goals:** public KVM, Funnel, Serve migration, private CA installation, LAN/IP certificate trust, hostname/account changes, OS upgrade, physical video/HID, or bypassing immutable release delivery. No new enrollment/reset is needed.

## Decisions

### 1. Separate SNI virtual host

Keep default/AP servers unchanged. Add only an exact-name TLS virtual host referencing a root-owned, versioned certificate pair. Reuse identical peer/protocol-header overwrites, body limits, no-buffering and WebSocket behavior. Do not copy identity from Tailscale-specific request headers or trust arbitrary forwarded headers. The backend remains loopback-only.

An optional root-owned enabled-config directory with an empty-safe wildcard include allows offline boot without a certificate. No include is loaded from application-writable directories. Explicitly preserve default-server selection; tests must cover no-SNI, unknown SNI, own FQDN and mismatched Host cases.

Alternative: replacing default TLS would change preserved LAN certificate identity and still not make IP names valid. Serve would introduce another proxy and identity/trust boundary. Neither is chosen.

### 2. Bounded root certificate lifecycle

Provision only through an explicitly approved installer/operator action, then a fixed root systemd service/timer. No web sudo grant, free-form command or hostname parameter. Pin the approved exact FQDN in root configuration and require it to equal freshly observed Self.DNSName and permitted CertDomains. An identity rename fails closed rather than automatically disclosing a new name.

Use a trusted absolute CLI, fixed argv, isolated Python, sanitized environment, trusted working directory, private staging and process-group timeout. A lightweight timer checks local eligibility every60 seconds with up to15 seconds randomized delay, so first enrollment does not wait a day. It requests issuance only when no valid pair exists, or renewal when remaining validity is within30 days. Persist a one-hour cooldown after an external issuance failure; periodic status observation must not bypass it. Bound each worker to180 seconds including lock wait; no busy retry loop. Verify actual CLI options on the installed version before implementation. Missing prerequisites produce an actionable waiting state, not enrollment or networking changes. The UI shows pending progress; it does not promise a fixed certificate-issuance time.

Private key mode0600, root-owned non-user-writable parents, no secret output or Git storage. Validate exact SAN, validity, chain and key/certificate match before activation. Do not print private-key material. Do not write to `/etc/opikvm/tls.crt` or `.key`.

### 3. Transaction and coexistence

Use one fixed root-owned TLS lock. Coordinate platform changes with the existing updater/installer lock order, using the existing update lock as the outer lock before the TLS lock; never acquire these in the opposite order. The installer must not synchronously start a TLS job that waits on its own held lock: arm the timer after health and allow a detached later invocation. Existing updater worker/recovery admission remains intact.

Stage a complete versioned pair and vhost, fsync, then atomically select the candidate configuration. Before reload run nginx validation. The running nginx workers keep the old configuration until validation/reload succeeds. On validation/reload/readback failure restore prior pointers/configuration and confirm retained service health. Publish active metadata only after an exact-SNI loopback TLS readback observes the expected leaf; this is activation evidence, not client trust evidence.

Do not mutate live TLS state during an unfinished installer/update recovery journal. Include new config/service/timer resources and enable links in installer transaction/recovery coverage. Preserve current valid certificate state across unrelated application rollback; TLS renewal and application rollback must not partially restore mismatched cert/key pairs.

Installer review remediation: durably publish an exact boolean `finalized: true` in the existing private journal before removing it, after either healthy activation or completed rollback. Recovery cleans a finalized record without replaying platform changes. Once terminal publication starts, activation errors preserve the healthy current candidate and report uncertain finalization rather than starting rollback against a possibly finalized record. If terminal publication itself was interrupted, offline recovery may see either the former pending record (conservative rollback) or the finalized record (cleanup only); do not promise candidate retention across that uncertainty. No additional permanent transaction copies are introduced.

### 4. Honest readiness and browser links

Publish only root-owned non-secret metadata: approved own FQDN, active fingerprint, expiry, observed boot identity and controlled phase/error/backoff. Unprivileged application code may read but not write it. Validate schema, ownership, expiry and binding to current daemon/boot identity; malformed, stale or mismatched metadata is not readiness. After reboot, reconcile the actual served leaf before publishing ready again; this does not disable previously verified LAN. Installer loopback health remains independent of first-use certificate enrollment, so arming the timer after health cannot deadlock installation.

Prefer the own FQDN for copy/open only when the matching certificate was activated and remains valid. Retain own IPs as diagnostics without describing them as trusted certificate URLs. Show a clear HTTPS-preparation/error state rather than a fabricated ready link. Keep current own-address checks and stale-response/session-epoch guards.

First completion of setup verification requires this confirmed remote-TLS readiness in addition to the existing network/update/credential-generation checks. Do not revoke already-verified usable LAN merely because remote TLS later expires or Tailscale disappears. No automatic navigation, login-cookie transfer, input capture or insecure fallback. Different origins require their ordinary login.

### 5. Consent and delivery

Issuance publishes the exact FQDN in public certificate logs. Owner approval must cover this disclosure before any `tailscale cert` call. No client trust store or original certificate is changed. Approval of a new hostname is not inferred from later daemon metadata.

This draft is local and unapproved. Implementation/source tests can proceed after approval without publication; immutable deployment still requires a committed exact source revision. If Git remains paused, stop at tested source and do not install a dirty checkout. A single consolidated approval may explicitly lift only the commit/push deferral while keeping Gitea unused.

## Risks / Trade-offs

- Public DNS-name disclosure → explicit exact-name consent; no account or node rename as a workaround.
- ACME/network/rate-limit failures → retain valid active pair, persisted issuance cooldown and clear status; do not loop or tear down LAN.
- Expired certificate → remote-ready false; ordinary client validation remains enabled, LAN recovery retained.
- Power loss or concurrent update → durable complete versions, journal/lock discipline, activation readback and rollback fixtures.
- Stale root status → identity/expiry validation and boot-time reconciliation before readiness.
- Changed update platform allowlist → explicit staged installer upgrade; never weaken routine updater provenance checks.
- Tailscale DNS/IPv4 reachability on a personal client → test actual DNS and IPv6 transport separately; a certificate does not repair routing.

## Migration Plan

1. Approve this exact four-artifact contract, CT disclosure and Git delivery scope.
2. Implement on Pi with native RED/GREEN fixtures and source review; preserve accepted first-stage behavior.
3. Deliver only through the approved staged immutable path, with rollback and preserved local/AP/default identity.
4. Obtain and activate the own certificate through the bounded root action; verify public leaf, ordinary DNS/HTTPS, app auth and same-origin assets from the real client.
5. Test renewal failure, expiry projection, reboot with no Internet, installer rollback and service continuity. Keep unexecuted live/physical gates unchecked.
6. Archive this change only after its criteria pass; other OpenSpec changes retain their own unfinished hardware/network gates.

## Reference sources checked

Official Tailscale HTTPS/CLI documentation was retrieved through read-only search after the configured extraction backend failed. Vendor guidance supports the CT disclosure and responsibility for file-based renewal; local source and live read-only results determine this design.

- `https://tailscale.com/docs/how-to/set-up-https-certificates`
- `https://tailscale.com/kb/1080/cli`
- `https://nginx.org/en/docs/http/configuring_https_servers.html`
