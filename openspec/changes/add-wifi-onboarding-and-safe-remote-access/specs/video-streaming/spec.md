# Video Streaming Spec Delta

## Purpose

Defines discovery and browser streaming of the managed computer's HDMI output through a USB UVC capture device, including runtime tuning and recovery.

## ADDED Requirements

### Requirement: UVC capture discovery
The system SHALL discover a USB UVC HDMI capture device without assuming that `/dev/video0` is the capture device and SHALL report whether a usable capture is present.

#### Scenario: Capture is connected at boot
- **WHEN** a supported UVC capture device is present during startup
- **THEN** the system selects it and reports video as available

#### Scenario: Capture is connected late
- **WHEN** no capture exists at startup and a supported device is connected later
- **THEN** the system detects it and makes streaming available without reinstalling the service

### Requirement: Low-latency browser stream
The system SHALL provide an authenticated browser video stream with bounded buffering and SHALL support MJPEG for the first working release when WebRTC would materially delay delivery.

#### Scenario: MJPEG-capable capture
- **WHEN** the selected capture produces MJPEG at the configured mode
- **THEN** the service streams frames without unnecessary video transcoding

#### Scenario: Client disconnects
- **WHEN** the last browser stream client disconnects
- **THEN** capture resources associated only with that client are released or the shared streamer remains bounded and healthy

### Requirement: Runtime video settings
The system SHALL let an authenticated user choose an allowed resolution, frame rate, and quality value and SHALL apply valid settings without exposing arbitrary command execution.

#### Scenario: Valid settings are saved
- **WHEN** the user submits an allowed resolution, FPS, and quality
- **THEN** the settings are persisted and the video service applies them

#### Scenario: Invalid settings are rejected
- **WHEN** a value is outside the configured allowlist or range
- **THEN** the request is rejected without changing the active stream configuration
