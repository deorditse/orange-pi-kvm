# Trusted Management HTTPS

## Purpose

Provide a normally trusted browser origin for this appliance's own private-tailnet management address while preserving local recovery, application authorization and existing device identity.

## ADDED Requirements

### Requirement: Explicit own-name certificate consent
The system SHALL obtain public certificates only for the exact own Tailscale FQDN explicitly approved by the owner after disclosure that the machine name and tailnet DNS suffix become public certificate-log information. It SHALL NOT publish a different name automatically, reset enrollment, change the tailnet or install a client CA.

#### Scenario: Consent has not been granted
- **WHEN** only discovery or planning is authorized
- **THEN** no certificate issuance, tailnet administrative change or trust-store mutation occurs

#### Scenario: Identity has changed
- **WHEN** the current own FQDN no longer equals the approved certificate target
- **THEN** issuance and trusted-link readiness fail closed with an actionable message, without re-enrollment or publication of the new name

### Requirement: Distinct trusted and recovery origins
The appliance SHALL provide ordinary certificate trust for its approved full tailnet hostname while preserving its existing default LAN TLS certificate identity and AP HTTP boundary. It SHALL NOT claim that this certificate validates IP addresses, short names or local discovery names, and SHALL NOT enable public KVM publication.

#### Scenario: Personal client opens approved hostname
- **WHEN** the permitted tailnet client resolves the approved own hostname and opens its HTTPS origin
- **THEN** normal trust-chain and hostname validation succeeds without insecure flags or custom CA installation
- **AND** ordinary application authentication is still required

#### Scenario: Local or AP access remains needed
- **WHEN** certificate issuance, renewal, remote DNS or Tailscale is unavailable
- **THEN** the existing usable LAN/AP access policy and default local certificate remain intact
- **AND** recovery does not claim public-CA trust for an IP or local name

### Requirement: Durable bounded certificate lifecycle
Certificate preparation and renewal SHALL be bounded privileged operations with a fixed approved name, no general web execution authority, private key protection, complete pair validation and serialized atomic activation. Unrelated application update/rollback SHALL preserve a coherent active TLS pair. Failed issuance SHALL NOT stop a working LAN or delete a still-valid certificate.

#### Scenario: Candidate cannot activate
- **WHEN** SAN, chain, key match, validity, nginx validation, reload or active-leaf readback fails
- **THEN** the candidate is not reported active, the last usable configuration is retained or restored and the failure is observable without exposing secrets

#### Scenario: Network is unavailable during renewal
- **WHEN** renewal cannot obtain a certificate within its deadline
- **THEN** the operation terminates with a controlled status, preserves any valid active pair and does not change Wi-Fi, SSH or credentials

#### Scenario: Interrupted or concurrent platform operation
- **WHEN** reboot, update recovery or another platform transaction overlaps TLS lifecycle work
- **THEN** incomplete candidate state cannot publish readiness or leave a mismatched key/certificate pair, and an established lock order prevents concurrent activation or deadlock

### Requirement: Own-identity trusted readiness
The browser SHALL receive a trusted remote address only from validated root-published activation evidence bound to current own identity and expiry. Merely Running, a certificate-eligible domain, a peer address or a browser success flag SHALL NOT establish certificate readiness.

#### Scenario: Eligible domain has no active certificate
- **WHEN** Tailscale reports a permitted own domain but no matching active unexpired certificate is confirmed
- **THEN** the UI shows HTTPS preparation/error and does not label the remote link ready

#### Scenario: Public metadata is stale or malformed
- **WHEN** activation evidence has invalid ownership/schema, expired validity or a mismatched own name
- **THEN** trusted readiness is false and no arbitrary URL becomes an enabled management destination

### Requirement: Preserve authorization and input boundaries
Trusted HTTPS SHALL preserve existing credential-generation, Origin, CSRF, restricted-session, setup and exclusive-input admission. First setup completion SHALL require confirmed trusted remote-TLS readiness alongside the existing server checks. A later remote-TLS outage SHALL NOT revoke previously verified working LAN merely because remote access is unavailable.

#### Scenario: New user has not completed verification
- **WHEN** a browser opens the trusted hostname before successful setup verification
- **THEN** ordinary setup-only authority remains enforced for operational HTTP, stream, WebSocket and HID paths
- **AND** opening the page or changing origin does not capture input or transfer credentials automatically

#### Scenario: Previously verified remote certificate expires
- **WHEN** remote certificate readiness is lost after successful verification
- **THEN** the remote-ready indicator becomes false without insecure fallback or disabling otherwise authorized usable LAN

### Requirement: Exact delivery and external evidence
Acceptance SHALL bind implementation, installed immutable release, served assets and real-client observations to their exact source revision. A transient namespace probe, synthetic UI, insecure HTTP client or loopback activation readback SHALL NOT substitute for normally trusted external-client access. If Git delivery is deferred, tested dirty source SHALL NOT be installed as a replacement for the immutable release.

#### Scenario: Git publication remains paused
- **WHEN** source implementation passes but commit/push is not authorized
- **THEN** delivery stays pending and production continues from its existing immutable release

#### Scenario: Client acceptance is recorded
- **WHEN** this capability is marked accepted
- **THEN** evidence includes normal DNS/HTTPS validation, real authenticated browser access, same-origin API/assets and preserved local/default behavior, separately from later physical video/HID tests
