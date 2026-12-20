# Automatic Updates Spec Delta

## Purpose

Defines safe automatic delivery of the configured repository's main branch without sacrificing device reachability, saved configuration, or the last working application.

## ADDED Requirements

### Requirement: Check main on boot and network connection
The appliance SHALL check the configured repository's `main` branch on each boot with infrastructure connectivity and on each subsequent infrastructure-network connection. Overlapping triggers SHALL be serialized or coalesced without blocking network establishment. An unchanged revision SHALL NOT restart running services.

#### Scenario: New revision at boot
- **WHEN** the appliance boots with connectivity and a newer compatible main revision exists
- **THEN** it checks and installs the candidate through the safe deployment flow and reports the resulting revision

#### Scenario: Connectivity returns after offline boot
- **WHEN** boot occurs offline and infrastructure connectivity is later established
- **THEN** a new update check runs without requiring a manual Git command or reboot

#### Scenario: Unchanged revision or duplicate event
- **WHEN** main already matches the installed revision or update triggers overlap
- **THEN** no redundant deployment, concurrent installation, or restart loop occurs

### Requirement: Trusted source and immutable candidate
The updater SHALL use a root-controlled repository configuration and source checkout, authenticate the remote transport, fetch only main, and validate candidate ancestry and revision identity before executing candidate code. User-writable checkouts SHALL NOT be executed by the privileged automatic updater. Documentation SHALL state that trusted repository main commits have device-code execution authority and SHALL explain how to disable automatic updates.

#### Scenario: Unexpected origin or divergent history
- **WHEN** the configured checkout origin is changed unexpectedly, local modifications exist, or fetched main is not a permitted fast-forward
- **THEN** the update is rejected, the installed release continues serving, and settings report an actionable error

### Requirement: Staged deployment and rollback
The updater SHALL prepare dependencies and validate the candidate before switching releases, retain a last-known-good release, perform bounded health checks, and automatically restore that release and affected platform files on activation failure. Update interruption SHALL leave a recoverable committed healthy release. Routine updates SHALL NOT reset settings, recreate Wi-Fi profiles, rebind working HID, perform operating-system package upgrades, or reboot the appliance.

#### Scenario: Candidate preparation fails
- **WHEN** fetching, dependency preparation, syntax validation, or compatibility validation fails
- **THEN** the active release is untouched and LAN KVM and SSH remain reachable

#### Scenario: Activated release is unhealthy
- **WHEN** a candidate fails application health checks after activation
- **THEN** the previous healthy release and affected platform configuration are restored and the failed revision is reported

#### Scenario: Update succeeds
- **WHEN** a compatible candidate passes preparation and activation health checks
- **THEN** the new SHA is committed as current, only affected runtime services restart, and panel credentials, Wi-Fi, Tailscale identity, TLS keys, and video settings are preserved

#### Scenario: Power loss during activation
- **WHEN** power is interrupted before the candidate is committed healthy
- **THEN** the next boot selects or restores the last committed healthy release before serving normal traffic

### Requirement: Visible update state
The authenticated settings page SHALL report installed and available revision, last check outcome, update progress, and rollback or failure status without exposing repository credentials.

#### Scenario: Operator checks settings
- **WHEN** an authenticated operator opens the software section
- **THEN** actual persisted updater state is shown and an offline check is distinguished from a successful no-update check

### Requirement: Visible and resumable initial update stage
After usable Wi-Fi the initial wizard SHALL resolve the application-update stage before proceeding to Tailscale. It SHALL observe or enqueue the existing root-controlled updater, coalesce duplicate requests and display actual checking, preparation, activation, success, failure and rollback states. It SHALL NOT manufacture percentages or label an offline/failed check as an up-to-date result. No OS image flashing, SD-card reformat, OS package upgrade or routine reboot is included.

#### Scenario: New compatible revision during initial setup
- **WHEN** a compatible newer trusted main revision is available after Wi-Fi enrollment
- **THEN** it is staged and activated automatically, the page explains that software is being updated and may temporarily reconnect, and only authoritative successful activation advances the update result
- **AND** credentials, Wi-Fi, Tailscale identity and TLS keys are preserved

#### Scenario: Resume after application restart
- **WHEN** update activation restarts the web process or a browser reloads
- **THEN** the wizard retrieves persisted progress/result for the same update operation and installed revision, resumes without password/Wi-Fi resubmission, and does not reinstall the same revision in a loop

#### Scenario: Check unavailable or healthy rollback
- **WHEN** the bounded update attempt has failed, is offline, rejects an incompatible candidate, or has restored a verified healthy previous release
- **THEN** the page shows the real result and offers retry or explicit continuation on the current version without claiming it is latest
- **AND** the server binds any continuation acknowledgement to that completed operation and installed revision; an active install, pending recovery journal or failed rollback cannot be bypassed by acknowledgement or client flags

#### Scenario: Updated state belongs to another operation
- **WHEN** a client sends an old success/acknowledgement or reads stale progress after a network/setup generation changed
- **THEN** it cannot resolve the current update stage; fresh authoritative operation state is required and an unchanged revision never causes a redundant restart
