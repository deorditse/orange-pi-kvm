# Design

## Context

See `proposal.md` for motivation. The implemented baseline uses FastAPI/static UI, a dedicated video worker, a root-owned operation-scoped helper, systemd services, atomic credential state and staged installation. The screenshot shows its current console-token first-run page, which is the subject of this revision. Existing code authenticates HTTP/WS with Basic Auth and restricts old factory credentials to the observed setup AP; the new in-page login/session boundary must replace that assumption consistently. Preserve the existing single-radio network handoff and working SSH path; `/dev/video0` may still be a non-UVC Cedrus device, independently of login success.

## Goals / Non-Goals

**Approved remote development workflow:** after the user's explicit steering, `/home/orangepi/orange-pi-kvm` on the Orange Pi is the authoritative Git working tree. Preserve the local partial snapshot, transfer it once with base/content/mode verification, then apply subsequent edits and run tests on the board through SSH. Scratch mirrors are only patch transport/review artifacts, not a second development checkout. Keep `/opt/orange-pi-kvm` on its prior immutable healthy release until acceptance. Commit and push from the board only after verification; use a transient forwarded Mac SSH agent for write access without copying private keys or replacing the board's read-only deploy key.

**Goals:**

- Make first boot and network recovery deterministic and recoverable on a single Wi-Fi radio.
- Keep the web process unprivileged while allowing a narrow set of system changes.
- Separate independently failing hardware/network components into observable service boundaries.
- Preserve the existing simple HID and MJPEG path where it satisfies acceptance tests.
- Make all secret-bearing flows non-echoing and journal-safe.

**Non-Goals:**

- Public Internet exposure, Tailscale Funnel, reverse SSH, or router port forwarding.
- Power switching, virtual media, BIOS-specific automation, or absolute tablet HID.
- Mandatory WebRTC in the first release.
- Supporting arbitrary Linux network managers in one implementation; the installer detects and requires NetworkManager for managed onboarding.

## Decisions

### 1. NetworkManager owns both client and setup profiles

Use `nmcli` argument arrays and NetworkManager connection profiles. The setup profile uses `192.168.4.1/24`, shared IPv4, SSID `OrangePi-KVM-Setup`, and WPA2 password `12345678`, with explicit RSN protocol and CCMP pairwise/group ciphers (no WPA1/TKIP). The watchdog preserves any active infrastructure Wi-Fi connection with usable LAN addressing, including manually recovered `resume-wifi`. It tries saved infrastructure profiles before activating setup mode within 90 seconds. Missing Internet access alone is not Wi-Fi failure: LAN KVM must continue to work offline. On a single radio AP and infrastructure modes are exclusive; a stable recovery AP is not interrupted every 30 seconds for blind retries. Explicit UI connect or a reboot retries saved Wi-Fi; invalid credentials restore AP within the deadline.

Alternative considered: hostapd + dnsmasq. It offers more captive-portal control but creates competing ownership of one radio and more failure modes on Armbian. NetworkManager's shared mode is the simpler v1.

### 2. A privileged helper exposes fixed operations

The FastAPI process remains `opikvm`. Root-required actions are performed by an installed helper invoked through tightly scoped sudoers rules. The helper accepts only structured subcommands and validates service names, hostnames, video values, and network operations; it never accepts arbitrary shell fragments. Python subprocess calls use argument arrays and redacted errors.

Alternative considered: run FastAPI as root. Rejected because browser-reachable code would gain unnecessary system authority.

### 3. Persistent state is split from secrets

Store non-secret appliance state as root-owned JSON under `/etc/opikvm/` with an atomic temp-file/rename flow. Store password hashes rather than plaintext panel passwords. Let NetworkManager store Wi-Fi secrets in root-readable connection profiles. Consume a Tailscale auth key once through stdin/argument handling supported by the installed CLI and do not write it into application state.

The legacy base64 panel password is migrated during installation and is not considered secure storage.

### 4. Simple login followed by mandatory password replacement — approved for apply

Replace the normal console-token form with a two-step browser flow. Step 1 is a small login form: login prefilled `admin`, empty password input and a first-use hint `admin / 12345678` only while the device is unconfigured. Step 2 has just new password, repeat password and Save; a closed optional `Изменить логин` control permits renaming the authenticated account. Keeping `admin` is valid. Hostname, Wi-Fi and Tailscale are not part of this step. After atomic success, issue a fresh normal browser session and start the required connection wizard without another login prompt. Later account changes retain current-password reauthentication.

The factory identity has only a password-change capability, not a normal authenticated account. Enforce this on every API and input/stream path, including legacy Basic-Auth requests: before password replacement deny video, HID, status/diagnostics, scans, network/hostname/Tailscale changes, video settings, service restart, reboot and updates status. Allow only public static login assets, minimal authentication state, login/logout and first-password replacement. The privileged helper rechecks stored credential state and current proof under its credential lock; a web-supplied completion flag alone cannot authorize it. New password must be 8–256 characters, differ from `12345678` and the old factory `123`, and match its confirmation. Preserve the active login when no replacement login is supplied.

Implementation integration contract: `GET /api/auth/session` returns `authenticated`, `password_change_required`, `factory_login_available` and, only for an authenticated session, `username` and `csrf_token`. `POST /api/auth/login` takes `username/password`; `POST /api/auth/password` requires `password`, `password_confirmation` and `current_password`, with optional `username` and header `X-CSRF-Token`; `POST /api/auth/logout` uses the same CSRF header. Login and password-save return the fresh session description and cookie. The browser keeps the just-entered current-password proof only in a closure during the two-step flow and clears it after completion/failure; it is forwarded to the root helper through stdin for reauthentication, not stored in a server session. If the restricted page is reloaded and that volatile proof is lost, show login again rather than adding a current-password field or persisting the secret. Existing privileged recovery remains separate. `ApplianceStateStore.ensure()` is the privileged install-time migration entry; reads do not randomly regenerate or mutate persisted credentials.

Fresh install initializes `admin / 12345678` with replacement required. Upgrade converts only the exact old unfinished factory state (`123 / 123`, not arbitrary incomplete accounts). Configured custom accounts retain their login/hash/settings. A stored password matching a known factory password must remain replacement-required, even if an old completion flag says otherwise; do not silently make a weak account fully privileged. Invalid/corrupt state fails closed rather than recreating defaults. Updates and reboot never re-enable factory login after successful replacement; only an explicit privileged reset can do so. Retain the old credential fields and keep the old onboarding flag false while replacement is required, but do not rely on that flag alone: old operational routes also require the hash-quarantine compatibility protection below.

Alternative considered: keep the token form or rely on the browser's Basic-Auth popup. The former does not satisfy the requested novice flow; the latter cannot reliably provide an in-page password-change wizard or logout. Do not put passwords/tokens in URLs or localStorage to work around browser WebSocket authentication.

Rollback compatibility implementation: while replacement is required, serialize the stored password hash with a non-hash `!` quarantine prefix. The new reader validates and unwraps that marker without changing the original hash/salt or exposing a plaintext password; the actual old reader and Basic verifier cannot authenticate it. Normal configured credentials remain in their compatible shape. An old release reached by rollback before rotation therefore fails closed for factory access, rather than silently granting old operational APIs; recovery requires the corrected release or privileged console flow.

Migration first journals the stable helper bytes/mode/ownership and prior web activity, atomically installs a temporary DENY helper, stops only web and drains supported older non-exec bash helper writers by trusted-UID script FD paths (including deleted replaced files). Drain and credential-lock waits are bounded to 10 seconds each; an inspection failure aborts closed. Pathname FD matching is not a general inode-identity or arbitrary-root-write defense. After draining, the shared credential lock protects the read/commit. Failure or crash recovery restores the helper and previous web activity without restoring a superseded credential snapshot. Network/HID services are not stopped or rebound. Unprivileged native fixtures expose only their own actual helper PID through a private proc view; production root retains the full fail-closed proc scan.

#### Browser session and request boundary

Use random opaque, server-side browser sessions with only token digests kept in the web process; do not add a reusable hardcoded signing key. Replacement-only sessions expire after 10 minutes; normal sessions expire after 8 hours and are bounded in number. Session tokens never enter URLs, localStorage, logs or diagnostic responses. Cookies are host-only, HttpOnly and SameSite=Strict, with Secure on HTTPS. HTTP cookies are allowed solely on the genuinely active isolated setup AP, verified from the actual network mode and trusted source; those sessions cannot be replayed as LAN/tailnet sessions. A web restart invalidates in-memory sessions and presents login again without changing credentials.

Keep the public login shell separate from protected data. The browser uses cookie sessions for fetch, video and WebSocket input; preserve valid Basic-Auth clients against the same credential-generation and replacement-required checks. Ordinary browser 401 responses must not trigger native Basic-Auth popups. Login requires an exact same-origin Origin and JSON content type; subsequent cookie-authenticated mutations also require a session-bound CSRF proof. Missing/foreign origins and required proofs fail closed. Explicit non-browser Basic requests without ambient cookie authority retain compatibility; an invalid cookie proof must not silently fall back to another auth mode. WebSocket admission retains its same-origin and single-controller boundary. Trust proxy TLS/client identity only from the actual loopback nginx peer, never arbitrary forwarded headers.

Rate-limit failed logins per trusted client and globally (5 failures per client/minute, 30 globally/minute), bound session and limiter tables, and return a retry delay without echoing submitted credentials. Concurrent first-login sessions are permitted only as replacement capabilities: one atomic winner consumes the old credential generation; every other factory session becomes invalid. Password/login replacement and logout release held input and revoke the affected sessions. Replacement invalidates all prior account sessions; its successful browser receives a newly minted normal session.

#### Reachability matrix

The managed computer connects through USB HID and HDMI capture, not appliance Wi-Fi. The browser client connects through one of these network modes:

| State | Browser address | Credentials | Allowed operations |
| --- | --- | --- | --- |
| Clean boot, no saved working Wi-Fi | `http://192.168.4.1/` on setup AP | `admin / 12345678` then restricted session | Only mandatory password replacement and optional login change; AP remains reachable |
| Incomplete setup, existing working LAN | `https://LAN_IP/` | `admin / 12345678` then restricted session | Only mandatory password replacement and optional login change; keep active Wi-Fi |
| Incomplete setup, tailnet or public path | Tailnet/public address | No factory login | No claim, video, input or configuration through this path |
| Configured, infrastructure Wi-Fi | `https://LAN_IP/` | Saved panel credentials | KVM and all settings including Tailscale; no Tailscale prerequisite |
| Configured, Wi-Fi recovery AP | `http://192.168.4.1/` | Saved panel credentials | Recovery/settings and KVM if capture/USB available |
| Configured, tailnet online | `https://TAILSCALE_IP/` or MagicDNS | Saved panel credentials | KVM and settings under tailnet ACLs |

HTTP is confined to the genuinely active setup-interface path; LAN uses HTTPS with a documented self-signed-certificate warning. Factory eligibility uses the trusted client path and server-observed setup/LAN interfaces, excluding tailnet addresses and failing closed on observation failure; a generic private source subnet or a spoofed forwarded header is insufficient. Root-loopback health remains a separate read-only installer path, not a browser authentication bypass. A working infrastructure connection is not sacrificed to display login or save a password. For a later explicit network change, the UI explains the expected disconnection, persists the transaction result and provides target addresses; failed replacement retains the previous profile and restores it or AP.

The existing hashed, rate-limited, 10-minute single-use console bootstrap may remain as a privileged recovery tool, but it is not shown or required in the ordinary first-login flow and grants no default-password KVM bypass. Its expiry/reuse protections remain unchanged.

#### Tailscale is a separate settings action

After password replacement, the connection wizard requires usable Wi-Fi, a resolved visible application-update stage, Tailscale authorization and explicit server verification before operational KVM/settings access; the current first-stage contract and acceptance are defined in Decision 9. Failed enrollment preserves local wizard access and working Wi-Fi. Once verified for the current credential generation, temporary Tailscale loss does not revoke local KVM. Credential replacement remains independent of network enrollment.

The approved wizard shows a visible Wi-Fi selection list and password first, browser-first Tailscale authorization second, and a connection-check action third. Current usable infrastructure Wi-Fi may be retained and already valid Tailscale enrollment reused; do not force AP mode or ask for saved secrets again. Auth keys remain advanced. The owner authorizes the board on the official Tailscale site; the browser client also needs the permitted tailnet for external access.

Return a canonical `dashboard_url` and `device_name` from the daemon's own identity, never from peers. Prefer a validated own IPv4 address in `100.64.0.0/10`; otherwise accept only a syntactically valid own MagicDNS hostname under `.ts.net`. Omit the URL unless the daemon is running and an eligible own address exists. Frontend navigation also validates the destination before exposing a link. Display plain device/address text, an explicit `Открыть управление` link and copy action with readable manual fallback. Explain the existing local-certificate warning. Use normal HTTPS port 443 and `/`; all application requests remain relative to that opened origin.

Do not silently redirect the LAN setup tab when only the appliance has joined: the current browser may not yet have Tailscale. Explicitly opening the validated link preserves the LAN tab, leads to ordinary panel login when its host-only cookie is absent, and then shows the control dashboard. Do not copy cookies, passwords or session handles across origins. Remote setup/status/copy/navigation must not open a HID socket. Handle malformed status, disappearance of a previously valid address, pending authorization, stale authenticated requests and unavailable clipboard without leaving actionable stale links.

### 5. Video is a dedicated long-running service

A video worker discovers a UVC device and owns ffmpeg. It writes the most recent JPEG frame to a bounded local distribution mechanism consumed by the web process. For implementation simplicity, a Unix-domain socket or loopback-only MJPEG endpoint may be used, but it must have bounded memory and reconnect when capture appears late. The web service authenticates clients before relaying frames.

Alternative considered: keep one ffmpeg process per browser. Rejected because multiple clients multiply capture access and CPU usage. WebRTC remains a later change if measured MJPEG latency or bandwidth fails acceptance.

### 6. systemd units are independent but ordered

- `opikvm-gadget.service`: oneshot, configfs gadget creation, before web.
- `opikvm-network.service`: long-running Wi-Fi/setup state machine, after NetworkManager.
- `opikvm-video.service`: restartable capture worker, does not block web/network.
- `opikvm.service`: unprivileged API/UI, after local filesystems and optionally gadget.
- `opikvm-tailscale.service`: coordinates status/enrollment after `tailscaled` and network availability without owning the distro's `tailscaled.service`.

The web UI remains available when video or Tailscale is down.

### 7. Captive behavior has a guaranteed manual URL

The guaranteed setup path is `http://192.168.4.1/` on port 80. Common captive-detection HTTP paths and optional DNS redirection may be provided, but automatic OS popup is not an acceptance requirement because client behavior varies. No HTTPS interception is attempted.

### 8. Status uses observable kernel/service state

HID device nodes, UDC state, selected UVC device, NetworkManager state, Tailscale JSON status, onboarding state, and systemd service state are reported separately. `UDC configured` is the software proxy for a connected managed computer; actual driverless HID enumeration is a physical acceptance step.

#### Authenticated top-menu connectivity and names — approved

Keep two small labelled indicators in the existing authenticated header, visible in the screen and settings views: `Wi-Fi: подключён · <SSID>` and `Tailscale: подключён · <tailnet>`. They are the explicit exception to advanced-only technical diagnostics, not another status grid. Preserve the password-only first-login page and existing authentication boundaries; no public network-status endpoint is added.

Expose additive, nullable public identity fields through the existing protected status response. Obtain the actual active SSID through bounded read-only NetworkManager queries on the observed Wi-Fi interface; a connection profile such as `resume-wifi` is not proof of its SSID. Setup mode is labelled `Точка доступа` with its observed/configured setup SSID, not client-connected. Missing SSID does not invent an identity or make an otherwise observed working LAN fail.

For Tailscale, use only the appliance daemon's `CurrentTailnet.Name`, with `CurrentTailnet.MagicDNSSuffix` as a clearly network-level fallback when the name is absent; otherwise show `имя сети недоступно`. Do not infer the network from `Peer`, browser status, `Self.HostName` or an old saved enrollment. Preserve existing own-address/dashboard-link validation unchanged. The official upstream `ipn/ipnstate/ipnstate.go` defines these network identity fields; verify compatibility with the actual board daemon during apply.

Reuse the existing authenticated single-flight refresh lifecycle. Render names with textContent, not HTML; keep names bounded and wrap within the available width. Independently render working, pending, disconnected and unavailable states, with text labels rather than color alone. Clear both displayed identities and positive indicators on transport failure, logout and authentication-epoch replacement; stale completions cannot repaint a newer session. While Tailscale is not connected, do not retain its former active network name. A Wi-Fi indicator refers to local LAN association, not proof of Internet availability.

Verify native backend/frontend regressions and desktop/phone fixtures before staged deployment. Header observation itself never mutates networking. The user approved the combined wizard/header implementation and delivery with «выполняй», renewed by «продолжай»; no repeated phase approval is needed. Real AP/client and external-browser acceptance remain separate from fixture evidence and still gate archive.

### 9. Первый законченный этап: загрузка, сеть, обновление и Tailscale

Это новая ревизия контракта от 2026-12-07; apply ожидает единый approve после доставки обновлённых файлов. Предыдущий мастер Wi-Fi → Tailscale → verify является установленным baseline, а не доказательством нового сценария. Рабочие результаты/код из отдельного route-refactor change сохраняются, но его незавершённый checker не становится главным результатом этой итерации и не считается принятым.

#### Участники и порядок

Управляемый компьютер даёт питание и позже USB/HDMI; сетевой узел — Orange Pi. Настройку и последующий вход делает личный ноутбук/телефон пользователя. Для этого этапа устанавливать Tailscale на управляемый компьютер не требуется.

0. ОС и systemd загружаются, watchdog проверяет наблюдаемую пригодность LAN. Обычный первый вход/обязательная смена заводского пароля остаются предпосылкой, существующий пароль не сбрасывается.
1. **Wi-Fi:** использовать уже рабочую сохранённую сеть либо поднять AP, показать список SSID и принять пароль выбранной сети. Перед single-radio switch показать, что AP временно исчезнет, как переподключиться и куда открыть панель. Сохранить результат до смены сети.
2. **Обновление ПО:** root-controlled updater проверяет trusted main, автоматически применяет совместимый новый release и показывает реальные стадии. Это обновление приложения/служб, не перепрошивка SD/ОС и не apt upgrade. Неизменившийся SHA не перезапускает службы.
3. **Tailscale:** повторно использовать рабочую identity; иначе создать одну авторизацию и дать официальную ссылку. Pending attempt, повторный клик и polling не запускают новый interactive login. После owner authorization дождаться Running и собственного адреса, не browser-success alone.
4. **Инструкция и проверка:** установить Tailscale на личный клиент, войти в тот же permitted tailnet, показать собственный HTTPS-адрес Orange Pi с копированием. Явная server verification проверяет предпосылки. Отдельно открыть адрес с личного клиента из другой сети. Переход на страницу управления не захватывает input и не означает приёмку физического видео/HID.

#### Reachability matrix

| Состояние | Адрес и клиент | Authority / доступные действия |
| --- | --- | --- |
| Boot без usable saved Wi-Fi / recovery | Клиент подключается к `OrangePi-KVM-Setup`; ручной гарантированный URL `http://192.168.4.1/` | Существующий panel login; factory — только разрешённый local first claim/password change; обычная session — setup/retry/logout |
| Сохранённая рабочая LAN | Текущий HTTPS IP либо фактически объявленное локальное mDNS-имя | Не отключать LAN ради AP. После normal login — setup до проверки, затем ordinary management |
| AP→client transition | Один радиомодуль; клиент переподключается к выбранной сети и открывает заранее показанный local management URL | Durable transaction; на новом origin может требоваться повторный вход. Cookie/пароли автоматически между origins не переносить |
| LAN без Интернета/GitHub | Та же локальная HTTPS-панель | Показать offline, retry или допустимое продолжение текущей версии; не форсировать AP только из-за Internet failure |
| Обновление / restart web | Та же локальная панель, короткое переподключение | Наблюдать сохранённый root update job/result, не открывать control и не запускать повторную установку |
| Tailnet после authorization | Только HTTPS own-IP/own-DNS Orange Pi; личный клиент состоит в разрешённой tailnet | Обычный panel login. Factory claim через tailnet запрещён; ссылки Peer/произвольные URL запрещены |
| Wi-Fi исчез после работы | Ограниченный reconnect, затем прежняя AP/`192.168.4.1` | Прежний panel account; смена сети без сброса паролей/identity. AP стабильна до явного Connect или boot retry |

**Локальный адрес после handoff:** в проверенном baseline нет активного Avahi. Чтобы не требовать SSH/поиска DHCP-адреса на роутере, добавить локальное mDNS discovery (Avahi) в explicit installer, использовать реально объявленное имя существующего hostname и показывать observed IP как fallback. Не выдумывать, что `<hostname>.local` уже разрешается; проверить на реальном Mac и после reboot, учитывать конфликт имён. mDNS не заменяет проверку разрешённой private network и не публикует KVM в Интернет. Для сетей с client isolation, captive portal или неподдержанной enterprise-аутентификацией не обещать этот consumer-Wi-Fi flow без отдельной поддержки.

#### Update lifecycle и restart/resume

Переиспользовать существующий immutable root updater, lock/coalescing, health/rollback и root-owned status. Новый код не исполняет mutable SSH checkout от root. Добавить коррелируемый job/result ID и boot/network/installed-revision evidence в public-safe persisted update progress; не хранить пароли в этом статусе. API мастера получает только allowlisted phase/outcome/revisions/error/retryability, без journal/credentials/config contents.

Предлагаемые setup-only endpoints: `GET /api/setup/update/status`, `POST /api/setup/update/check`, `POST /api/setup/update/continue`. Существующий ordinary `/api/updates/status` не становится публичным. Поле `setup.step` расширяется стадией update и инструкцией готовности; точные route inventory/role tests обновляются вместе с кодом. Все три новых действия требуют normal post-password authority; mutations сохраняют Origin/CSRF. Root helper умеет только фиксированное enqueue/reconcile/acknowledge operation, без пользовательских shell commands/URLs/revisions.

Root systemd job остаётся ограниченным существующим 10-минутным deadline с cleanup/recovery; браузерный timeout не означает успех/завершение root job. UI показывает фактические фазы, а не придуманный процент. Перезапуск web не сбрасывает panel credentials/Wi-Fi и не повторяет тот же update. После возврата показывается результат того же job и продолжается незавершённый шаг.

При `unchanged`/verified `updated` шаг принят. При завершённом offline/rejected/failed либо успешном healthy rollback разрешено явное «Продолжить на текущей версии», привязанное сервером к реальному terminal job и текущему installed SHA. Нельзя подтвердить клиентским флагом активную установку, pending recovery journal или rollback_failed. Это сознательный trade-off: временный GitHub outage не блокирует всю настройку; UI не утверждает, что версия последняя. После перехода снова проверить все prerequisites, не доверять старому ответу или acknowledge другой операции.

#### Security и Tailscale

Сохранить process-local verification latch, связанный с authenticated credential generation. `POST /api/setup/verify` требует авторитетно разрешённый update stage, свежий usable infrastructure LAN и Running с валидным own Tailscale address, затем повторно проверяет generation. Игнорировать supplied success flags, Peer identity и URL как замену daemon evidence. До verification нет operational settings/admin/stream/WS или hardware diagnostics. HTTP boundary остаётся до payload parsing, WS имеет отдельный gate до accept/lock/HID.

Restricted factory session не получает networking/update/Tailscale authority. Optional console bootstrap остаётся отдельной capability. Повторный запуск страницы/password/login не меняет Wi-Fi и не удаляет Tailscale identity. Logout или transient TS outage после принятой generation не выключают рабочую LAN; restart/rotation требуют reverify, но не credential reset.

При Tailscale pending helper/UI coalesce-ят попытку, сохраняют действительный official URL только в разрешённом secret-safe месте и открывают его повторно без regen node key. Новый login только при явном retry действительно expired/failed attempt. Причина прежнего отсутствия первой netmap не доказана: сначала воспроизвести без reset и собрать bounded public status evidence, не делать гипотетическую DNS/410/account-reset «починку».

Для финальной HTTPS-ссылки брать только own valid IP/DNS. Отдельно объяснить доверие к сертификату, если текущий локальный сертификат не доверен; не выдавать curl -k за browser acceptance и не включать Tailscale HTTPS/tailnet admin settings без владельца. Сначала проверить настоящую локальную страницу; свежий read-only preflight уже дал LAN HTTPS 200 с отключённой проверкой TLS, что не подтверждает доверие браузера.

#### Recovery и критерий готовности

Рабочая LAN определяется адресацией/режимом, не Internet probe. Если saved network не восстановилась, AP должна быть connectable, выдать DHCP и открыть страницу в пределах 90 секунд от соответствующего boot/loss; сохраняются профиль и аккаунт. На ошибочном первоначальном handoff вернуться в AP; при смене рабочей LAN сначала восстановить предыдущую сеть, затем AP. Не флапать AP фоновыми попытками, пока пользователь редактирует настройки.

Тесты с реальным radio loss разрешены только после независимой проверки timed rollback на устройстве и сохранения резервного maintenance пути. Если Mac теряет и Интернет для агента, заранее нужен отдельный management/Internet канал; не отключать его вслепую. Power-cycle, client association и owner authorization отделять от mocks и выполнять с минимальными неизбежными действиями пользователя. Не сбрасывать существующий аккаунт ради factory-test; настоящий clean-first-boot тест требует отдельной согласованной тестовой карты/среды.

Первый этап завершён только после native/browser regression plus real boot/saved-network/AP association/DHCP/successful and failed handoff/recovery/update or unchanged/error+rollback+resume/Tailscale Running/own address/client instructions and actual other-network browser login. Если часть проверена только disposable fixtures (например, power interruption в середине установки), явно указать это и не выдать за физическую приёмку. Видео/host-received HID в этот список не входят; общий archive широкого change остаётся закрыт до его остальных требований.

## Risks / Trade-offs

- [The shared factory password now permits first claim from infrastructure LAN] → This intentionally weakens the old console-only first-claim boundary; anyone on that permitted local network can claim an unconfigured unit first. Require explicit revised approval, block tailnet/public factory login, rate-limit attempts, and deny all device control until atomic replacement. Do not describe forced replacement as eliminating the first-claim risk.
- [Cookie sessions introduce ambient browser authority] → Enforce same-origin/CSRF validation on mutations, HttpOnly/SameSite cookies, transport-scoped AP exceptions, generation revocation and WebSocket admission tests; keep secrets out of URLs/storage/logs.
- [Older releases do not understand new session/replacement state] → Preserve old credential fields and conservative old onboarding flags; test rollback before/after password commit. Rollback must not restore a superseded credential snapshot or re-enable factory credentials after a password was saved.
- [Single-radio Wi-Fi transition can strand the user] → Use a bounded activation watchdog and always restore the setup profile after failure.
- [Installer over SSH can disconnect itself] → Install profiles and services without activating the new network state until an explicit final step; print recovery instructions first.
- [NetworkManager may not manage the board's Wi-Fi] → Preflight and fail clearly rather than mixing managers.
- [MJPEG uses more bandwidth than WebRTC/H.264] → Prefer capture-native MJPEG, bound buffering, expose tuning, and measure on real hardware before deciding on a WebRTC follow-up.
- [Tailscale CLI behavior varies by version] → Query machine-readable status and treat enrollment output as untrusted/redacted; verify the installed version on the board.
- [Port 80 requires privilege] → Use systemd socket/proxy capability or a narrow redirect/proxy owned by root; do not grant the Python process unrestricted root.

## Migration Plan

1. Capture current repository and board baseline.
2. Install new files alongside existing files and create `/etc/opikvm/` state with restrictive ownership.
3. Initialize the new factory identity only for clean install or exact old unfinished factory state. Preserve configured/custom credentials. Record mandatory replacement independently of network readiness, keep rollback-compatible fields and fail closed on corrupt state.
4. Install and daemon-reload all units and privileged rules without immediately switching Wi-Fi.
5. On the recovered board retain `resume-wifi`, SSH, existing custom credentials and configuration; deliver first-login migration without switching the radio or rebooting. Do not issue console tokens as the normal entry path. Install the AP profile without activating it. Arm a timed rollback to known-good Wi-Fi before intentional AP testing; cancel it only after successful real-client association and panel access.
6. Verify setup AP, onboarding, Wi-Fi, Tailscale, HID, video, and recovery on hardware.
7. Rollback by disabling new units and restoring the previous `/opt/orange-pi-kvm`, env file, and service files; the uninstall path must not delete unrelated network profiles.

### systemd 247 privilege-transition compatibility

The chosen web boundary is an unprivileged `opikvm` process invoking only a fixed root-owned sudo helper. On systemd 247 several hardening switches implicitly set kernel NoNewPrivs even when `systemctl show` reports `NoNewPrivileges=no`: ProtectKernelTunables, ProtectKernelModules, ProtectKernelLogs, RestrictSUIDSGID, LockPersonality and MemoryDenyWriteExecute are incompatible with that deliberate transition. Omit those switches from the web unit only; preserve User/Group, ProtectSystem=strict, ProtectHome, PrivateTmp, ProtectControlGroups and narrow writable directories. Other services which do not use sudo retain their own hardening. Validate the actual `/proc/PID/status` and a sandboxed helper invocation, not only unit text or systemctl's configured-value report.

### Automatic update architecture

Use a boot oneshot plus a NetworkManager infrastructure `up` dispatcher hook to enqueue the same updater. A lock coalesces overlapping triggers; a successful current-SHA check does not restart services. Offline triggers have bounded network timeouts and are nonfatal; no periodic polling is required by this scope. Dispatcher hooks enqueue work rather than blocking NetworkManager. Updater restart must not recursively trigger an endless update loop.

Fetch only `main` from the root-controlled configured repository (`https://github.com/deorditse/orange-pi-kvm.git` for this board) into a dedicated root-owned checkout, not the writable user's SSH clone. Verify origin identity and a fast-forward relationship; reject divergence/rewind, local modifications, and submodule/foreign hooks. HTTPS transport authenticates the source; unsigned main commits are trusted, so repository write access is effectively device-code/root authority and must be documented. Updates do not require a GitHub private key or token on a public-repository installation.

Stage immutable SHA-addressed releases and dependencies before switching a current-release pointer. Refactor the existing destructive full installer out of the routine update path: no apt upgrade, network-profile recreation, env-file reset, credential reset, gadget rebind, or host reboot for a normal application update. Preserve state, settings, TLS keys and NetworkManager profiles outside release directories. Apply only allowlisted project platform resources; validate syntax and systemd configuration before switching. Restart only affected runtime units. Run bounded loopback application and component health checks independent of capture/Tailscale presence. If health fails, switch back and restore affected unit/config files, then restart the previous release. Power interruption recovery must select the last committed healthy release. Keep one previous release and expose current/available SHA, last-check result and rollback error in authenticated settings.

Alternative considered: run `git pull && install.sh` as root at every network event. Rejected: it consumes user-writable source, deletes the live install, overwrites configuration, reruns apt/pip, and restarts the network service that can sever SSH. Automatic schema-breaking migrations are excluded; unsupported upgrades leave the current release serving and report an actionable error.

### Evidence and revision boundary

Historical discovery and exact deployment/test results live in `evidence.md`; they are not current architecture assumptions. The supplied screenshot shows the old console-token first-run page. This revision changes that entry path, not the radio, hardware, remote-access publication or updater trust model. Following artifact delivery the user approved the combined scope with «приступай»; apply may proceed. Previous green tests/deployment do not prove the revised behavior.
