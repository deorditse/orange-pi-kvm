# Settings Navigation Spec Delta

## Purpose

Определяет простые тематические настройки и адресуемые browser-состояния Orange Pi KVM, сохраняя серверную авторизацию, последовательность первоначальной настройки, безопасное освобождение ввода и рабочий локальный доступ.

## ADDED Requirements

### Requirement: Small settings entry point

The application SHALL expose `/settings` as a short menu linking to `/network`, `/remote`, `/account` and `/device`, without expanded forms, technical component grids, transaction identifiers, revision hashes or long instructions. It SHALL preserve an explicit return to the screen and compact authenticated Wi-Fi/SSID and Tailscale/tailnet indicators. Long addresses SHALL be available in relevant details rather than crowding the header. Each page SHALL have a clear heading, keyboard-accessible navigation, labelled controls and a visible focus state.

#### Scenario: Settings overview
- **WHEN** a verified user opens `/settings`
- **THEN** the page shows the four named sections and their short observable state without displaying their forms or administrative controls
- **AND** selecting a section changes both the content and the browser pathname

#### Scenario: Phone and keyboard use
- **WHEN** settings are used at phone or desktop widths or with keyboard navigation
- **THEN** the menu, back action and status labels remain readable without horizontal page overflow and interactive targets remain at least44px high

### Requirement: Focused honest configuration pages

The application SHALL show current Wi-Fi and explicit replacement on `/network`, separate Tailscale/HTTPS states on `/remote`, credential replacement on `/account`, and device naming with closed advanced maintenance/video/update options on `/device`. It SHALL preserve existing features and confirmations, while presenting one main next step instead of a wall of technical output. Unknown and failed outcomes SHALL remain distinguishable from success. Diagnostic details SHALL not expose secrets.

#### Scenario: Connected Wi-Fi and explicit change
- **WHEN** a connected user opens `/network`
- **THEN** the current network and explicit change action are apparent, and replacement form and connection-loss warning appear only in the change flow
- **AND** an interrupted request with unknown outcome does not display successful connection until confirmed by the device

#### Scenario: Connected Tailscale with pending or failed HTTPS
- **WHEN** the device is Running in Tailscale but root TLS readiness is missing, failed, malformed, expired or foreign
- **THEN** `/remote` distinguishes connection from HTTPS availability, does not offer re-enrollment as its main action, and provides no active trusted open/copy destination

#### Scenario: Own trusted remote destination
- **WHEN** authoritative own-domain TLS readiness is valid
- **THEN** `/remote` allows explicit open/copy of the exact own certified URL, without automatic navigation, shared-login assumptions or input capture
- **AND** instructions for the personal client are available on demand rather than permanently expanded

#### Scenario: Existing protected actions remain available
- **WHEN** a verified user needs credentials, hostname, video options, update status or confirmed maintenance
- **THEN** the corresponding section retains the existing controls and server prerequisites, without moving active-session input actions behind settings navigation

### Requirement: Addressable UI with bounded shell delivery

The application SHALL support direct GET loading and browser refresh for `/`, `/settings`, `/network`, `/remote`, `/account`, `/device`, `/login`, `/password`, `/setup/network`, `/setup/update`, `/setup/remote` and `/setup/verify`. The returned shell SHALL disclose no protected state. UI routing SHALL use an explicit bounded route set and SHALL NOT turn unknown API/WebSocket/asset paths, path traversal variants or unexpected methods into a successful HTML response.

#### Scenario: Direct authenticated section loading
- **WHEN** an authorized verified client directly loads or refreshes any supported settings URL
- **THEN** the correct section opens after session/state observation without returning to the screen or losing the selected section because of polling

#### Scenario: Unknown path isolation
- **WHEN** a client requests an unknown UI URL, unknown API/WS/asset URL, unsupported method or encoded path outside the allowed set
- **THEN** the server returns the appropriate error rather than serving a generic successful index response or invoking a helper

### Requirement: Server-authoritative navigation admission

The application SHALL derive allowed views from the existing server session, mandatory password-change state, authoritative setup step and verified credential generation. A pathname or browser history entry SHALL NOT unlock data, operational settings, stream or input. Unauthenticated users SHALL be routed to `/login`, replacement-required users to `/password`, and unverified users to the authoritative `/setup/...` step. Previously verified LAN availability SHALL survive later remote outages as before.

#### Scenario: Direct bypass by URL
- **WHEN** an unauthenticated, replacement-required or unverified client enters `/`, `/settings`, `/account`, `/device` or a later setup path
- **THEN** the UI resolves to its permitted state and direct API/stream/WS requests retain the existing authentication, restricted-session, Origin/CSRF, generation and setup denials

#### Scenario: Verified LAN during remote outage
- **WHEN** an already verified credential generation loses Tailscale or HTTPS readiness temporarily
- **THEN** local screen/settings remain available and the UI does not force a new setup cycle or switch Wi-Fi

### Requirement: Browser history and asynchronous ownership

The application SHALL support normal same-origin links, Back/Forward and direct deep links without replaying mutations. Scheduled polling SHALL NOT create history entries, reopen unrelated sections, overwrite active drafts or navigate a verified user away from the chosen page. Late responses SHALL respect both authenticated-session and navigation ownership. Credentials, keys and tokens SHALL NOT enter URLs, history state or browser storage; secret fields SHALL be cleared on submission, departure and logout.

#### Scenario: Settings history and scheduled polling
- **WHEN** a user navigates `/settings` to `/network` to `/remote`, uses Back/Forward and allows a scheduled status refresh to complete
- **THEN** pathname and displayed section stay consistent and the refresh neither opens the screen nor adds history entries

#### Scenario: Late response after departure or logout
- **WHEN** a scan, mutation or clipboard operation completes after the initiating page or authenticated session has been left
- **THEN** it cannot repaint another page, restore an obsolete session, replay a mutation or show a stale successful destination

### Requirement: Navigation never acquires input

Opening, refreshing or returning through browser history to any UI route SHALL NOT automatically claim input, enter pointer lock, perform enrollment or change networking. Leaving the KVM view SHALL release held input, close input/CAD channels and exit pointer lock. Returning to the screen SHALL require the existing explicit connect action before control resumes. Settings SHALL not retain an image-stream consumer merely by being open.

#### Scenario: Leave and return to control
- **WHEN** an active controller enters settings and subsequently returns by internal navigation or browser Back
- **THEN** input is released on departure and remains disconnected on return until explicit reconnection

#### Scenario: Passive settings access
- **WHEN** a client directly opens a settings page or its state is polled
- **THEN** no HID claim, enrollment, radio/profile change, reboot or service restart is initiated
