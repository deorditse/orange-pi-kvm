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
