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
The ordinary first-run panel SHALL accept factory login `admin` and password `12345678` only on the active local setup AP or HTTPS infrastructure LAN while password replacement is required. Factory login SHALL open only a mandatory password-change screen. The user MUST supply and confirm a new password of 8–256 characters different from known factory passwords; keeping login `admin` SHALL be allowed and changing the login SHALL be optional. First-run password replacement MUST NOT require a console token, hostname, Wi-Fi credentials or Tailscale authorization. Successful replacement SHALL atomically disable factory login and open the authenticated connection wizard, not the operational dashboard.

#### Scenario: Default credentials during setup
- **WHEN** password replacement is required and a client authenticates with `admin` / `12345678` through the permitted setup AP or HTTPS LAN path
- **THEN** only the password-change screen is available; no screen stream, input, diagnostics or administrative/network operation is authorized

#### Scenario: User attempts to retain defaults
- **WHEN** the submitted new password is `12345678`, `123`, fails the password policy or differs from its confirmation
- **THEN** replacement is rejected, stored credentials remain unchanged and the current AP or LAN connection is preserved

#### Scenario: Onboarding has completed
- **WHEN** password replacement was successfully committed
- **THEN** factory credentials and all outstanding factory sessions are rejected, including after reboot, reinstallation or software update

#### Scenario: Initial setup through existing LAN
- **WHEN** an unconfigured device is already reachable on working infrastructure Wi-Fi
- **THEN** the user can log in with `admin` / `12345678` over HTTPS and set a new password without a console token, network resubmission or Wi-Fi interruption

#### Scenario: Bootstrap token is expired or reused
- **WHEN** the optional privileged recovery tool is used with a bootstrap token that is invalid, older than 10 minutes, already consumed or superseded
- **THEN** recovery provisioning is denied with rate limiting and no token or credential is exposed; this tool is not required by ordinary first login

#### Scenario: Login replacement is optional
- **WHEN** the user saves a valid new password without requesting a login change
- **THEN** the authenticated login is retained, including `admin`; expanding the optional login control permits a validated replacement login without extra required setup fields

#### Scenario: Factory login attempted through tailnet
- **WHEN** a client attempts factory login through Tailscale, a public path, plain infrastructure HTTP or spoofed forwarding headers
- **THEN** factory authentication is denied, regardless of whether that source uses a private address

#### Scenario: Concurrent first claim
- **WHEN** two restricted factory sessions submit password replacement concurrently
- **THEN** exactly one atomic credential change succeeds and the other session cannot overwrite that new account or regain factory authority

#### Scenario: Upgrade of an existing account
- **WHEN** an existing configured account is upgraded to the revised login flow
- **THEN** its custom credentials, hostname and network configuration are preserved; only exact unfinished legacy factory state is converted to the new factory identity, and any stored known factory password remains replacement-required

### Requirement: Wi-Fi and hostname configuration
After mandatory password replacement, the authenticated wizard SHALL display detected Wi-Fi networks as a visible selectable list, accept the chosen network password, and verify usable LAN before advancing to the application-update stage and then Tailscale. Hidden-network SSID entry SHALL remain available as a secondary option. Hostname changes SHALL NOT be required. Existing usable Wi-Fi SHALL be preserved and can satisfy this step without credential resubmission; successful and failed handoff results SHALL remain retrievable after reconnection. Saving a panel password alone SHALL NOT switch the radio or disable the only reachable AP. Credential enrollment SHALL remain separate from completion of connection verification.

#### Scenario: Successful network enrollment
- **WHEN** an authenticated user chooses a listed Wi-Fi network and submits its valid password and connectivity succeeds
- **THEN** the Wi-Fi configuration is persisted, setup AP is retired only after usable LAN is established, and the wizard advances to the application-update stage, then Tailscale, without requiring a hostname change

#### Scenario: Network enrollment fails
- **WHEN** submitted Wi-Fi credentials cannot establish connectivity
- **THEN** no secret is returned or logged and setup access remains available for retry

#### Scenario: Local onboarding without Tailscale
- **WHEN** a valid new password is saved while Tailscale is logged out
- **THEN** account activation completes and the connection wizard remains available, but stream/input and non-setup settings stay denied until Wi-Fi, an authoritative update outcome (or explicit permitted failure acknowledgement), Tailscale and server-side connection verification succeed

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

### Requirement: Portable recovery without factory reset
Ordinary Wi-Fi loss or relocation SHALL repeat network setup, not account enrollment. Recovery SHALL preserve panel credentials, saved profiles, authorized Tailscale identity and trusted update state. After the bounded recovery attempt it SHALL expose a stable setup AP until explicit user connection or a boot retry, rather than repeatedly dropping a user editing settings. Loss of only Internet, GitHub or Tailscale SHALL NOT be classified as loss of usable infrastructure LAN.

#### Scenario: Power-on with a saved usable network
- **WHEN** the appliance receives power, boots and can reuse saved infrastructure Wi-Fi
- **THEN** the LAN is retained, no password is requested again merely because of reboot, and the update/Tailscale setup flow uses observed current connectivity

#### Scenario: Relocation or lost router
- **WHEN** the current infrastructure Wi-Fi disappears and saved connectivity cannot be restored in the bounded budget
- **THEN** the same setup AP and manual URL return within the agreed recovery deadline, login uses the existing panel account and a new Wi-Fi selection is possible without a factory reset

#### Scenario: Reconnect after local recovery
- **WHEN** a user reconnects the appliance to a selected usable network
- **THEN** durable handoff results remain available, existing credentials and Tailscale enrollment are reused, and the wizard resumes the update/remote-access stage instead of creating another account or identity

### Requirement: Discoverable management after single-radio handoff
Before an AP-to-client switch the wizard SHALL show a usable local management discovery path and explain client reconnection. Installation SHALL provide actual local mDNS advertisement and the page SHALL use the advertised appliance identity, with observed IP fallback, not an assumed or fabricated .local address. Existing hostnames SHALL be preserved and name conflicts handled without silently linking another appliance.

#### Scenario: Client returns after Wi-Fi enrollment
- **WHEN** the user's Mac joins the selected infrastructure network after the AP stops
- **THEN** the announced appliance name resolves to this appliance and the panel can be reopened without SSH or guessing its DHCP address

#### Scenario: Discovery cannot be confirmed
- **WHEN** the network isolates clients, mDNS is blocked or a name conflict is unresolved
- **THEN** the page shows an honest recovery/fallback instruction instead of claiming the link works; manual AP access remains the guaranteed local recovery path
