# USB HID KVM Spec Delta

## Purpose

Defines driverless USB keyboard and relative-mouse emulation and the browser controls used to operate the computer connected to Orange Pi USB0.

## ADDED Requirements

### Requirement: Driverless composite HID gadget
The system SHALL configure Orange Pi USB0 as a composite USB HID gadget containing a boot-protocol keyboard and relative mouse that require no custom driver on the managed computer.

#### Scenario: Managed computer enumerates HID devices
- **WHEN** USB0 is connected by a data-capable cable to a powered managed computer
- **THEN** the computer detects a standard USB keyboard and relative mouse

#### Scenario: Managed computer connects after boot
- **WHEN** the Orange Pi has already booted and the managed computer is connected later
- **THEN** the HID gadget becomes usable without reinstalling or rebooting the Orange Pi

### Requirement: Browser keyboard forwarding
The system SHALL forward key press and release events, including Ctrl, Alt, Shift, Meta, navigation keys, function keys, and Ctrl+Alt+Delete, while preventing stuck keys when the control session ends.

#### Scenario: Key press and release
- **WHEN** an authenticated user presses and releases a supported key while KVM control is active
- **THEN** matching HID reports are delivered to the managed computer

#### Scenario: Control session loses focus
- **WHEN** pointer lock, browser focus, or the WebSocket session is lost
- **THEN** the system sends release reports for all held keys and modifiers

### Requirement: Browser relative-mouse forwarding
The system SHALL use browser pointer lock to forward relative X/Y motion, wheel motion, and left, middle, and right button state to the managed computer.

#### Scenario: Pointer lock input
- **WHEN** an authenticated user captures the pointer and moves or clicks the mouse
- **THEN** equivalent relative HID mouse reports are delivered to the managed computer

#### Scenario: Large movement
- **WHEN** a browser movement delta exceeds one HID report's signed range
- **THEN** the system emits multiple bounded reports preserving the total movement
