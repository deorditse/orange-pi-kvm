# Low-Latency Video Spec Delta

## Purpose

Обеспечивает отзывчивое удалённое управление при ограниченной пропускной способности через приоритет свежего защищённого видео, ограниченные очереди, адаптацию качества и отдельную надёжную доставку критического ввода.

## ADDED Requirements

### Requirement: Authenticated direct media transport

The system SHALL offer encrypted WebRTC UDP video inside the device's tailnet only after existing server authentication, setup, Origin/CSRF and credential-generation checks. Signalling and media sessions SHALL be bound to the initiating authenticated session. It SHALL NOT publish public media/admin endpoints, external relay or discovery dependencies, or bypass TLS/authentication to improve speed. Local HTTPS signalling and reliable input SHALL remain separate from media. Managed client VPN policy SHALL remain unchanged.

#### Scenario: Authorized tailnet viewer
- **WHEN** a verified authenticated user opens remote video
- **THEN** the browser receives media only through its authorized encrypted session and reports the actual selected transport/candidate type
- **AND** a direct overlay path is not described as bypassing an observed additional VPN underlay

#### Scenario: Session bypass and revocation
- **WHEN** an anonymous, restricted, unverified, foreign-Origin, expired or replaced session attempts signalling or media continuation
- **THEN** new access is denied and affected existing media sessions, including idle peers, are closed within2seconds of revocation observation
- **AND** another user's peer ID or malformed SDP cannot grant access or trigger arbitrary outbound connections

### Requirement: Bounded fresh video

The system SHALL prefer current frames over delayed history, bound pending raw frames and all application-owned media queues, and recover decodable video without replaying an accumulated backlog. Inter-frame codec recovery SHALL preserve reference correctness rather than arbitrarily discarding dependent packets.

#### Scenario: Slow viewer or loss
- **WHEN** bandwidth falls below the selected video rate or packets are lost
- **THEN** old pending raw frames are replaced, the media profile is reduced, and queue memory and presented frame age do not grow continuously

#### Scenario: Temporary interruption
- **WHEN** a2second delivery stall ends in a controlled impairment test
- **THEN** a fresh decodable frame is presented within1second of restored delivery without replaying the stalled history

### Requirement: Adaptive constrained-network operation

The system SHALL provide automatic bounded quality profiles, prioritize response latency over image quality, start with the lowest approved profile in strict-direct mode, and report unavailable/degraded transport honestly. Strict-direct mode SHALL reject TURN/relay/TCP media and SHALL NOT silently fall back to MJPEG; a separately selected legacy fallback SHALL NOT be labelled direct UDP. An additional client VPN underlay SHALL NOT be claimed absent without observed proof. A hardware encoder or achievable live frame rate SHALL NOT be inferred only from an encoder list or synthetic benchmark.

#### Scenario: Strict direct and speed-first admission
- **WHEN** strict-direct mode cannot establish and confirm an authorized direct UDP media path
- **THEN** it reports that direct operation is unavailable rather than starting TURN/TCP/MJPEG media
- **AND** when direct operation is confirmed it begins with the lowest approved image profile and upgrades quality only with measured headroom

#### Scenario: Measured weak-network acceptance
- **WHEN** the actual browser and server are tested at5Mbit/s/50msRTT/0%loss,2Mbit/s/100ms/1%loss, and1Mbit/s/200ms/3%loss
- **THEN** each cell has three60second measured runs, with p95 added presentation age over half the configured RTT no greater than300ms for the first two cells and500ms for the last
- **AND** a10minute soak in the last cell has no progressive backlog or memory growth
- **AND** failed or unmeasurable cells remain unaccepted rather than being replaced with synthetic performance claims

### Requirement: Reliable input independent of video backlog

The system SHALL preserve reliable ordered key/button/release delivery and explicit input acquisition. Motion coalescing SHALL preserve cumulative displacement and event boundaries without unbounded pending motion. Video congestion SHALL NOT cause replay of stale input, dropped releases or automatic input reacquisition.

#### Scenario: Input during congestion and departure
- **WHEN** video is congested and the user releases keys/buttons, blurs the window, leaves control or loses authorization
- **THEN** held input is cleared under the existing lifecycle contract and no buffered motion reappears after release or in a new session

#### Scenario: Controlled input transport timing
- **WHEN** a safe no-op input harness runs over the defined impairment matrix
- **THEN** p95 acknowledgement is no greater than configured RTT plus50ms, without injecting keys into the physical target
- **AND** physical HID response and video presentation are reported separately

### Requirement: Demand-driven resource lifecycle

The system SHALL start capture and encoding only for admitted video consumers. An idle media listener SHALL NOT open the capture device, run an encoder or retain pending frames. When the last consumer disconnects, expires or is revoked, the system SHALL promptly stop its capture/encoder process groups, close consumer sockets and clear pending media; graceful process exit SHALL have a bounded timeout followed by forced cleanup. Video viewing SHALL NOT implicitly acquire HID control.

#### Scenario: No connected viewer
- **WHEN** no admitted video consumer is connected
- **THEN** no capture or encoder process remains running and no captured frame history is retained
- **AND** the lightweight listener and management services remain available for the next explicit connection

#### Scenario: Final viewer departs
- **WHEN** the last video consumer disconnects, including during blocked capture reads or retry backoff
- **THEN** pending capture work is cancelled, owned process descendants and sockets are cleaned up, and the next viewer starts a fresh capture epoch without duplicate producers

### Requirement: Preserve local access and reversible delivery

The system SHALL retain working LAN/authentication/SSH and an explicit legacy video fallback when tailnet UDP media is unavailable. New media resources SHALL be immutable, bounded, least-privilege and included in transactional installation/rollback. Credentials, system Python/OS, USB roles and managed client routes SHALL remain unchanged.

#### Scenario: Provider failure or absent tailnet
- **WHEN** the optional media runtime fails, is incompatible, loses its tailnet bind or does not meet acceptance targets
- **THEN** the device retains local access and legacy video capability and does not silently install an alternative architecture or upgrade the OS

#### Scenario: Failed installation
- **WHEN** activation of the new media resources fails
- **THEN** transactional rollback restores the prior release/resources/services without clearing credentials or interrupting the preserved network identity
