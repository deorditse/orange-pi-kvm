# Installation and Service Lifecycle Spec Delta

## Purpose

Defines clean installation, least-privilege service operation, startup ordering, recovery, diagnostics, and removal for the Orange Pi KVM appliance.

## ADDED Requirements

### Requirement: Clean-system installer
The project SHALL provide an automated installer for supported Debian/Armbian systems with Linux 6.1+ that installs dependencies, users, configuration, services, setup networking, Tailscale, and the web application without embedding user secrets.

#### Scenario: Supported clean installation
- **WHEN** the installer runs with root privileges on a supported Orange Pi system
- **THEN** it installs and enables the complete KVM stack and prints first-boot connection instructions

#### Scenario: Required hardware feature is missing
- **WHEN** no USB Device Controller or required kernel support is available
- **THEN** the installer or diagnostics reports the missing prerequisite clearly without inventing success

### Requirement: Separate managed services
The installed system SHALL use separate service units for USB HID gadget creation, web application, video capture/streaming, Wi-Fi/setup mode, and Tailscale control, with explicit ordering and automatic restart appropriate to each component.

#### Scenario: Normal boot
- **WHEN** the Orange Pi boots
- **THEN** the services start in dependency order and failure of video or Tailscale does not prevent setup/network recovery

#### Scenario: Component exits unexpectedly
- **WHEN** a restartable component terminates unexpectedly
- **THEN** its service manager retries it without exposing secrets in logs

### Requirement: Least privilege and secret handling
The web application SHALL run as an unprivileged system user, and Wi-Fi passwords, panel credentials, and Tailscale keys SHALL be stored or passed with restrictive permissions and excluded from logs and diagnostics.

#### Scenario: Diagnostic collection
- **WHEN** the diagnostic script is run
- **THEN** it reports component and hardware state without printing stored passwords, auth keys, or authorization tokens

### Requirement: Late hardware availability
The services SHALL tolerate the HDMI capture and managed computer being absent during boot and SHALL update operation when either is connected later.

#### Scenario: Boot without peripherals
- **WHEN** the device boots without capture or managed-computer USB connection
- **THEN** web, network setup, and diagnostics remain available and report the missing components

### Requirement: Safe removal
The project SHALL provide an uninstall path that disables and removes project services, application files, project-specific privileged rules, and optional setup profiles while preserving unrelated host networking.

#### Scenario: Uninstall completes
- **WHEN** the administrator runs the documented uninstall command
- **THEN** project-owned resources are removed and unrelated NetworkManager/Tailscale state is not silently destroyed

### Requirement: Verification documentation
The README SHALL document hardware wiring, installation, first boot, setup credentials, forced setup recovery, Tailscale access, diagnostics, video tuning, security boundaries, and uninstall.

#### Scenario: Operator follows first-boot guide
- **WHEN** an operator starts from a supported clean image and the documented hardware
- **THEN** the guide provides all steps needed to reach the setup panel and run acceptance diagnostics

### Requirement: Non-destructive installation and update migration
Reinstallation and software updates SHALL preserve panel credentials, Wi-Fi profiles, Tailscale identity, TLS keys, and saved video settings unless the administrator explicitly resets them. Migration of an already reachable board SHALL preserve its working SSH and infrastructure-network configuration and SHALL provide a timed recovery path before intentional AP testing.

#### Scenario: Update an already configured appliance
- **WHEN** the administrator upgrades the software or an automatic update is installed
- **THEN** saved configuration and network identity survive without requiring renewed onboarding

#### Scenario: AP verification fails during recovered-board deployment
- **WHEN** an intentional AP test cannot establish browser-client association
- **THEN** the armed recovery returns the board to its known-good infrastructure connection without requiring another local-console repair
