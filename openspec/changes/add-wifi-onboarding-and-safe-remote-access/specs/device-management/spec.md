# Device Management Spec Delta

## Purpose

Defines the authenticated browser controls and status needed to operate, diagnose, and safely manage the Orange Pi KVM appliance.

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
The normal dashboard SHALL prioritize only the remote screen and explicit connect/disconnect and fullscreen actions. Settings SHALL be reachable through one clearly labelled control. Technical component states, service names, update SHAs, video tuning and administrative actions SHALL remain available under closed-by-default advanced settings rather than competing with everyday control. Interface copy SHALL use short, plain Russian labels and actionable empty/error states. Simplification SHALL NOT remove authentication, provisioning safeguards, network recovery or input-release behavior.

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
