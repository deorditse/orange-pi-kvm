# Wi-Fi Onboarding Spec Delta

## Purpose

Defines first-boot setup, Wi-Fi enrollment, credential replacement, hostname configuration, and automatic recovery access when normal networking is unavailable.

## ADDED Requirements

### Requirement: Setup access point
The system SHALL create a WPA2/RSN CCMP-only setup network with SSID `OrangePi-KVM-Setup`, password `12345678`, and Orange Pi address `192.168.4.1` on first boot without usable saved infrastructure Wi-Fi or when saved Wi-Fi cannot be established. It MUST NOT advertise WPA1/TKIP.

#### Scenario: First boot setup deadline
- **WHEN** a cleanly installed device boots without a working saved Wi-Fi connection
- **THEN** the setup network is connectable and the setup panel responds at `http://192.168.4.1/` no later than 90 seconds after boot begins

#### Scenario: Saved Wi-Fi becomes unavailable
- **WHEN** the device cannot restore a saved Wi-Fi connection within the configured recovery timeout
- **THEN** it re-enables the same setup network and panel

#### Scenario: Existing working Wi-Fi before onboarding
- **WHEN** a manually saved infrastructure profile is already connected with usable LAN addressing while onboarding is incomplete
- **THEN** the system preserves that connection and SSH reachability instead of forcing setup AP mode

#### Scenario: LAN remains usable without Internet
- **WHEN** infrastructure Wi-Fi has usable LAN addressing but Internet or Tailscale is unavailable
- **THEN** LAN panel access continues and setup AP is not forced solely by the Internet failure

#### Scenario: Current Mac joins setup network
- **WHEN** a current macOS browser client joins the setup network using the documented password
- **THEN** association succeeds with RSN/CCMP, DHCP supplies an address, and the setup URL responds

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

#### Scenario: Initial setup through existing LAN
- **WHEN** an administrator issues a bootstrap token through the local privileged console and enters it over the LAN HTTPS setup page
- **THEN** the user can set non-default panel credentials and hostname without interrupting the active Wi-Fi connection; default `123/123` remains rejected over LAN

#### Scenario: Bootstrap token is expired or reused
- **WHEN** a submitted bootstrap token is invalid, older than 10 minutes, already consumed, or superseded
- **THEN** provisioning is denied with rate limiting and no stored token or credential is exposed

### Requirement: Wi-Fi and hostname configuration
The setup panel SHALL list detected Wi-Fi networks, accept an SSID/password and valid hostname, and verify usable LAN connectivity before retiring setup mode. Onboarding SHALL complete with new panel credentials independently of Tailscale authorization. Successful handoff and failed handoff results SHALL remain retrievable after browser reconnection.

#### Scenario: Successful network enrollment
- **WHEN** valid Wi-Fi credentials and hostname are submitted and connectivity succeeds
- **THEN** the configuration is persisted, the hostname is applied, and the setup access point is disabled

#### Scenario: Network enrollment fails
- **WHEN** submitted Wi-Fi credentials cannot establish connectivity
- **THEN** no secret is returned or logged and setup access remains available for retry

#### Scenario: Local onboarding without Tailscale
- **WHEN** valid local settings and Wi-Fi are saved while Tailscale is logged out
- **THEN** local onboarding completes, authenticated LAN KVM is enabled, and Tailscale can be configured later in the settings page

### Requirement: Single-radio recovery behavior
The system SHALL safely switch one Wi-Fi radio between client and access-point modes without leaving the user permanently unable to recover configuration.

#### Scenario: Client activation interrupts setup
- **WHEN** the device must stop the access point to test client Wi-Fi
- **THEN** a bounded watchdog restores setup mode if client activation does not succeed

#### Scenario: Stable recovery session
- **WHEN** recovery AP is active and a user is editing settings
- **THEN** background blind client retries do not repeatedly tear down the AP; explicit connect or a reboot can retry saved Wi-Fi

### Requirement: Local setup reset
The system SHALL provide a root-authorized local command that removes saved onboarding network state and re-enables setup mode without exposing stored secrets.

#### Scenario: Administrator requests reset locally
- **WHEN** the administrator runs the documented reset command on the Orange Pi
- **THEN** saved client network enrollment is cleared and setup mode is enabled
