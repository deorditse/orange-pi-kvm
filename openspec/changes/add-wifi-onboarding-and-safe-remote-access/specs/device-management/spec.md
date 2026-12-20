# Device Management Spec Delta

## Purpose

Defines the authenticated browser controls and status needed to operate, diagnose, and safely manage the Orange Pi KVM appliance.

Operational authenticated access below means an account whose mandatory password replacement is complete. A restricted first-login session is not an operational authenticated account.

## ADDED Requirements

### Requirement: Consolidated status
The panel SHALL display separate current states for USB keyboard, USB mouse, USB gadget connection, HDMI capture, Wi-Fi mode and address, Tailscale, video service, and onboarding state.

#### Scenario: Status refresh
- **WHEN** an authenticated user opens or refreshes the panel
- **THEN** each component is shown independently so one failed component does not mask the others

#### Scenario: Managed computer connection proxy
- **WHEN** the USB Device Controller reports `configured`
- **THEN** the panel identifies the managed-computer USB connection as active while documenting that physical HID enumeration is confirmed by hardware testing

### Requirement: Fullscreen KVM
The panel SHALL offer a user-initiated fullscreen mode for the video/control area and SHALL preserve release-all safety when fullscreen or pointer lock exits.

#### Scenario: Enter and leave fullscreen
- **WHEN** a user toggles fullscreen
- **THEN** the KVM area enters or exits fullscreen and leaving control releases held input

### Requirement: Allowlisted service restart
The panel SHALL allow an authenticated user to restart only explicitly approved KVM services through a privileged boundary.

#### Scenario: Approved service restart
- **WHEN** the user confirms restart of an allowlisted service
- **THEN** only that service is restarted and the action result is reported

#### Scenario: Unapproved service name
- **WHEN** a request names any service outside the allowlist
- **THEN** the request is rejected without invoking a shell or system manager action

### Requirement: Safe Orange Pi reboot
The panel SHALL require explicit confirmation before requesting an operating-system reboot and SHALL acknowledge the request before connectivity is lost.

#### Scenario: Confirmed reboot
- **WHEN** an authenticated user confirms reboot
- **THEN** the request is passed through the privileged boundary and the UI reports that the device is restarting

### Requirement: Unified settings page
The authenticated settings page SHALL provide Wi-Fi scanning and replacement, hostname and panel credential changes, independent Tailscale enrollment/status, video options, and update revision/status. Existing settings SHALL survive restart and software update. Missing HDMI capture SHALL be reported as missing hardware, not as a working stream merely because any video node exists.

#### Scenario: Settings after successful local onboarding
- **WHEN** an authenticated user opens settings from LAN or tailnet
- **THEN** all configuration sections remain available without repeating first-run setup or requiring Tailscale for local actions

#### Scenario: Cedrus exists without UVC capture
- **WHEN** the only video node is a platform codec rather than a USB HDMI capture
- **THEN** the page reports that HDMI capture is unavailable and continues serving other controls

#### Scenario: Credential replacement
- **WHEN** an authenticated user supplies current credentials and valid replacement credentials
- **THEN** replacement is atomic, defaults remain disabled, and the page explains how to reauthenticate

### Requirement: Minimal everyday dashboard
The normal dashboard SHALL prioritize the remote screen and explicit connect/disconnect and fullscreen actions. Settings SHALL be reachable through one clearly labelled control. Two compact Wi-Fi and Tailscale connectivity/name indicators SHALL remain visible in the authenticated top menu as defined below. Other technical component states, service names, update SHAs, video tuning and administrative actions SHALL remain available under closed-by-default advanced settings rather than competing with everyday control. Interface copy SHALL use short, plain Russian labels and actionable empty/error states. Simplification SHALL NOT remove authentication, provisioning safeguards, network recovery or input-release behavior.

#### Scenario: Everyday use
- **WHEN** a configured user opens the application through LAN or Tailscale
- **THEN** the remote screen and primary connection action are immediately apparent without a technical status grid, service selector, Git revision or default-credential instructions on the main surface
- **AND** opening settings or disconnecting releases held input and relinquishes the input socket

#### Scenario: Missing capture or unfinished setup
- **WHEN** hardware capture is absent or local provisioning is incomplete
- **THEN** the interface presents one understandable next step instead of a wall of diagnostics, and unfinished provisioning remains isolated from KVM input

#### Scenario: Less frequently used settings
- **WHEN** the user opens settings and expands advanced options
- **THEN** existing diagnostics, video tuning, revision status and confirmed administrative operations are still accessible

### Requirement: Top-menu network status and identity
The authenticated top menu SHALL show separate current Wi-Fi and Tailscale connection states and network names on both the screen and settings pages without opening an advanced disclosure. Wi-Fi SHALL identify the actual associated SSID, not merely a saved connection-profile name. Tailscale SHALL identify this appliance's current tailnet, not the browser client's network, a peer or the appliance hostname. Unknown names SHALL be labelled unavailable rather than guessed. Connected, connecting/authorization-required, disconnected, recovery-AP and status-unavailable states SHALL be distinguishable using text as well as color. The setup AP SHALL NOT be described as an infrastructure Wi-Fi connection. A failed refresh or logout SHALL invalidate stale connected states and stale network names. Long or unusual network names SHALL remain inert readable text without breaking desktop or phone layouts. Protected network status SHALL remain unavailable before mandatory password replacement completes, and status display SHALL NOT initiate input capture, enrollment or network changes.

#### Scenario: Connected networks in the top menu
- **WHEN** an operational authenticated user opens the screen or settings with working infrastructure Wi-Fi and connected Tailscale
- **THEN** the top menu shows Wi-Fi connected with its actual SSID and Tailscale connected with this appliance's actual current tailnet name
- **AND** both indicators remain visible without an advanced disclosure

#### Scenario: Wi-Fi without Tailscale
- **WHEN** Wi-Fi is usable but Tailscale requires authorization, is stopped or is unavailable
- **THEN** Wi-Fi remains independently shown as connected with its SSID and Tailscale displays its actual non-connected or unavailable state without a stale tailnet name

#### Scenario: Setup access point and unknown names
- **WHEN** the appliance is in recovery-AP mode or a network identity cannot be observed
- **THEN** the header explicitly identifies recovery AP or an unavailable name and does not substitute a connection-profile name, browser identity or peer identity

#### Scenario: Failed refresh, logout and pending first login
- **WHEN** status refresh fails, the user logs out or mandatory password replacement remains incomplete
- **THEN** a failed refresh replaces stale connectivity with an unavailable state, and logout or incomplete password replacement hides protected header status and clears its values
- **AND** merely reading or refreshing these indicators never opens an input channel or changes networking

#### Scenario: Long names on phones
- **WHEN** an SSID or tailnet name is long or contains markup-like characters and the page is viewed at desktop or phone widths
- **THEN** names are displayed as inert text, both labelled indicators remain usable and the page has no horizontal overflow

### Requirement: Required connection wizard before operation
After password replacement the application SHALL expose only connection setup and logout until server verification succeeds: a visible selectable Wi-Fi list and its password, an authoritative application-update stage, Tailscale enrollment, client-side instructions and an explicit connection check. KVM screen, input, video/fullscreen, ordinary credential/hostname settings, technical diagnostics and administrative actions SHALL remain hidden and server-denied, including direct API, Basic-auth, stream and WebSocket requests. Setup status, Wi-Fi scanning/connect/results, narrowly scoped update progress/check/failure-acknowledgement, Tailscale enrollment/status and recovery SHALL remain available to authenticated non-factory users. Verification SHALL freshly observe usable infrastructure Wi-Fi/LAN and a Running own Tailscale identity with a valid own address; client-supplied success flags SHALL NOT unlock operation. Verification SHALL bind to the authenticated credential generation and reject concurrent credential replacement. Restart or credential replacement SHALL require revalidation without resetting stored passwords or network identities. Once verified, temporary Tailscale loss SHALL NOT disable working LAN KVM. The check SHALL NOT claim external client reachability; that remains a separate physical acceptance step.

#### Scenario: Sequential setup from the access point
- **WHEN** an authenticated user with a replaced panel password reaches the appliance on its setup AP
- **THEN** only the Wi-Fi selection/password step and recovery/logout are initially available, followed by visible application updating, Tailscale, client instructions and explicit connection verification
- **AND** no input socket, stream or administrative action is started

#### Scenario: Direct bypass before verification
- **WHEN** an authenticated but unverified client calls non-setup APIs, video or input directly
- **THEN** the server denies access before reading hardware diagnostics or invoking helpers

#### Scenario: Check actual connection before unlocking
- **WHEN** the user requests connection verification
- **THEN** the server requires an authoritative resolved update outcome, freshly observes usable Wi-Fi/LAN and the board's Running own Tailscale address, rejects missing/peer-only/malformed identities, and unlocks only the same authenticated credential generation after success

#### Scenario: Preserve setup and previous verification
- **WHEN** verification fails before completion, or Tailscale temporarily drops after successful verification
- **THEN** incomplete setup remains retryable without changing Wi-Fi, while a previously verified account generation retains working LAN KVM

### Requirement: Simple browser login and forced password change
The browser SHALL present a small login form rather than requiring a console token or a native Basic-Auth dialog. Initial login SHALL default to `admin`; a factory-password hint SHALL be shown only for unconfigured devices. A replacement-required account SHALL see only new password, confirmation and an optional login-change control before the dashboard. No hostname or network fields SHALL be mandatory in that step. This restricted state MUST be enforced by the server, not just hidden controls.

#### Scenario: First login with defaults
- **WHEN** a permitted local client successfully logs into an unconfigured appliance using factory credentials
- **THEN** the next screen requires a new password and offers an optional login change, with no console-code or hostname field

#### Scenario: Direct bypass attempt
- **WHEN** a replacement-required identity directly requests stream/input, diagnostics, network scan/change, hostname, Tailscale, video settings, update status, service restart or reboot through cookies or Basic Auth
- **THEN** the server denies the request without exposing protected data, claiming input or invoking a privileged action

#### Scenario: Password saved
- **WHEN** a valid new password is atomically saved and the optional login is valid or unchanged
- **THEN** the browser receives a new normal session and opens the connection wizard without another login prompt; all previous account/factory sessions are revoked and operational functionality stays denied until connection verification

### Requirement: Browser session lifecycle and request integrity
Browser sessions SHALL be unpredictable, bounded and short-lived for password replacement, and MUST NOT expose bearer tokens in URLs, localStorage, logs or diagnostic responses. Cookies SHALL be host-only, HttpOnly and SameSite=Strict, with Secure for HTTPS; an HTTP exception SHALL be limited to the genuinely active isolated setup AP and SHALL NOT grant LAN/tailnet authority. State-changing cookie-authenticated requests SHALL require same-origin and CSRF validation. WebSockets SHALL retain same-origin, current-credential and single-controller checks. Compatible explicit Basic-Auth clients SHALL obey the same account restrictions without becoming a cookie/CSRF bypass. Login attempts SHALL be rate-limited per trusted client and globally.

#### Scenario: Foreign or missing browser request proof
- **WHEN** a browser mutation or login has missing/foreign origin or an invalid required CSRF proof, including spoofed untrusted proxy identity
- **THEN** it is denied before protected state changes, and submitted secrets are not echoed

#### Scenario: Logout, expiry or password replacement
- **WHEN** a session is logged out, expires, loses its credential generation or the web process restarts
- **THEN** it cannot access protected APIs or continue controlling HID; held input is released and the browser presents login without resetting stored credentials

#### Scenario: Existing explicit API clients
- **WHEN** a configured API client supplies valid explicit Basic credentials rather than a browser cookie
- **THEN** it retains authorized API access under the same replacement-required and credential-generation checks; browser cookies cannot use that path to evade CSRF validation

### Requirement: Focused first-stage completion
The first-stage wizard SHALL show Wi-Fi, application updating, Tailscale and final client instructions/connection verification as separate understandable stages. Existing safe first login remains a prerequisite. It SHALL explain the temporary disconnect during a single-radio handoff and web restart, preserve a recovery path and report completion only from authoritative stage outcomes. Technical diagnostics and physical video/HID acceptance SHALL remain outside this first-stage delivery.

#### Scenario: Setup resumes after interruption
- **WHEN** a browser reconnects after Wi-Fi handoff or application update
- **THEN** the current account and observed network/update/Tailscale state determine the next unfinished step without replaying password replacement, Wi-Fi secrets or completed installation

#### Scenario: No remote capture from setup completion
- **WHEN** first-stage setup succeeds or the user opens the displayed management address
- **THEN** the page can present the minimal management entry without automatically claiming keyboard/mouse input, starting an input session or pretending missing capture hardware is ready
