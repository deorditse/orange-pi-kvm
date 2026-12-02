# Wi-Fi Onboarding Spec Delta

## Purpose

Defines first-boot setup, Wi-Fi enrollment, credential replacement, hostname configuration, and automatic recovery access when normal networking is unavailable.

## ADDED Requirements

### Requirement: Setup access point
The system SHALL create a WPA2 setup network with SSID `OrangePi-KVM-Setup`, password `12345678`, and Orange Pi address `192.168.4.1` on first boot or when saved Wi-Fi cannot be established.

#### Scenario: First boot setup deadline
- **WHEN** a cleanly installed device boots without a working saved Wi-Fi connection
- **THEN** the setup network is connectable and the setup panel responds at `http://192.168.4.1/` no later than 90 seconds after boot begins

#### Scenario: Saved Wi-Fi becomes unavailable
- **WHEN** the device cannot restore a saved Wi-Fi connection within the configured recovery timeout
- **THEN** it re-enables the same setup network and panel

### Requirement: Mandatory first-run credential replacement
The setup panel SHALL accept username `123` and password `123` only while onboarding is incomplete and SHALL require a different non-default username/password combination before onboarding can complete.

#### Scenario: Default credentials during setup
- **WHEN** onboarding is incomplete and a client authenticates with `123`/`123` from the setup network
- **THEN** the setup form is available

#### Scenario: User attempts to retain defaults
- **WHEN** the submitted panel credentials remain `123`/`123` or fail the password policy
- **THEN** configuration is not completed and the setup network remains available

#### Scenario: Onboarding has completed
- **WHEN** onboarding was successfully completed
- **THEN** `123`/`123` no longer authenticates to the panel

### Requirement: Wi-Fi and hostname configuration
The setup panel SHALL list detected Wi-Fi networks, accept an SSID/password and valid hostname, and verify connectivity before retiring setup mode.

#### Scenario: Successful network enrollment
- **WHEN** valid Wi-Fi credentials and hostname are submitted and connectivity succeeds
- **THEN** the configuration is persisted, the hostname is applied, and the setup access point is disabled

#### Scenario: Network enrollment fails
- **WHEN** submitted Wi-Fi credentials cannot establish connectivity
- **THEN** no secret is returned or logged and setup access remains available for retry

### Requirement: Single-radio recovery behavior
The system SHALL safely switch one Wi-Fi radio between client and access-point modes without leaving the user permanently unable to recover configuration.

#### Scenario: Client activation interrupts setup
- **WHEN** the device must stop the access point to test client Wi-Fi
- **THEN** a bounded watchdog restores setup mode if client activation does not succeed

### Requirement: Local setup reset
The system SHALL provide a root-authorized local command that removes saved onboarding network state and re-enables setup mode without exposing stored secrets.

#### Scenario: Administrator requests reset locally
- **WHEN** the administrator runs the documented reset command on the Orange Pi
- **THEN** saved client network enrollment is cleared and setup mode is enabled
