# Design: два backend-контура без изменения API

## Context

См. proposal.md. Проверенный baseline: clean `main` на Orange Pi, HEAD `6779f833369e487e8c4f00e2f1bde714122e5795`. Dirty workstation checkout не является местом реализации. Текущий `app.py` одновременно создаёт runtime services, содержит access policy, Pydantic-модели, все HTTP/WebSocket handlers и общий middleware. Три security/API test modules patch-ят globals этого модуля; перенос требует явного обновления test seams, а не сохранения монолита через compatibility aliases.

## Goals / Non-Goals

**Goals:** физически разделить два предметных контура, иметь одну общую security policy и одно mutable runtime state, сохранить внешнее поведение и проверять границы исполняемыми тестами.

**Non-Goals:** новые URL, API versioning, отдельные процессы/пакеты/манифесты, frontend redesign, новые зависимости, изменение сетевой политики, сброс Tailscale, исправление недоказанной причины enrollment, расширение первой hardware-итерации.

## Decisions

### 1. Один Python-пакет, два предметных router-модуля

```text
src/opikvm/
  app.py                 # FastAPI composition, register middleware/handlers/routers
  api/
    __init__.py
    runtime.py           # единственные shared services, sessions, latch, HID lock
    access.py            # общие auth/Origin/CSRF/generation/admission helpers
    onboarding.py        # вход, password rotation, bootstrap, Wi-Fi/Tailscale, verify
    control.py           # settings/admin/video/HID и legacy privileged setup mutation
    common.py            # assets, health, совместимый /api/status
```

Модели запросов принадлежат своему предметному модулю. `app.py` не содержит предметных endpoints, моделей запросов, копий security policy или mutable service globals; он только собирает приложение. `runtime.py` и `access.py` не импортируют `app.py` или router-модули. Routers используют shared modules в одном направлении; скрытые `sys.modules` aliases, динамическое перенаправление атрибутов и зеркальные globals исключены. Это проще отдельных приложений/процессов и сохраняет один lifecycle.

### 2. Владение определяется authority, а не строковым prefix

| Владелец | Существующие маршруты | Сохранённая authority |
|---|---|---|
| onboarding | `/api/auth/session`, `/api/auth/login` | Session description/login по текущей transport/Origin/JSON/rate-limit policy; это не operational admission |
| onboarding | `/api/auth/password`, `/api/auth/logout` | Cookie session + текущие Origin/CSRF checks; restricted factory session разрешает только свой password/logout flow; обычная смена пароля требует verified generation |
| onboarding | `/api/bootstrap/status`, `/api/bootstrap/complete`, `/api/setup/bootstrap` | Метаданные/существующая отдельная console capability; HTTPS, single-use token и helper authority не ослабляются |
| onboarding | `/api/setup/status`, `/api/setup/verify` | Нормальные credentials после mandatory password replacement; verify — свежие server observations и generation recheck |
| onboarding | `/api/network/scan`, `/api/network/connect`, `/api/network/transaction`, `/api/network/transactions/{transaction}` | Authenticated setup/retry; transaction admission сохраняет exact 32 lowercase hex; restricted factory session не получает network mutation |
| onboarding | `/api/tailscale/status`, `/api/tailscale/login`, `/api/tailscale/login-url`, `/api/tailscale/key` | Authenticated setup; перенос обработчиков не запускает enrollment |
| control | `/api/settings`, `/api/settings/credentials`, `/api/settings/hostname`, `/api/updates/status` | Обычная authenticated session/допустимый non-browser Basic + verified generation; mutation дополнительно сохраняет CSRF/Origin/current-password checks |
| control | `/api/video/settings`, `/api/system/restart`, `/api/system/reboot`, `/stream.mjpeg`, `/ws/input` | Никакого управления до verification; отдельные confirmations/service allowlist, lifetime checks и exclusive HID admission сохранены |
| control | `/api/setup/complete` | Legacy privileged mutation, уже запрещённая до verification: имя `/setup/` НЕ превращает её в первоначально разрешённый setup endpoint |
| common | `/`, `/app.js`, `/style.css` | Публичная оболочка без protected state/media; asset root сохраняется при переносе файла |
| common | `/api/status` | До verification только setup snapshot, без обращения к HID/video diagnostics; после verification прежний полный ответ |
| common | `/healthz` | Loopback exemption только по существующей проверке реального peer и trusted forwarded identity; извне прежний authenticated/verified gate |

Точные методы и aliases фиксируются inventory из baseline и сравниваются с assembled route table. Имена, похожие на setup, сами по себе не дают разрешения. Неизвестные/ошибочные пути и методы не получают нового public/setup admission.

### 3. Общая security boundary, без изменения reachability

Сохранить общий HTTP authentication middleware и проверки внутри handlers. Вынести их реализацию в `access.py`, а не создать независимые политики для двух роутеров. При переносе не менять allowlist setup admission, порядок authentication → factory restriction/Origin/CSRF → generation/setup gate и sanitization validation errors.

WebSocket остаётся в control: same-origin и credentials проверяются до `accept`, HID lock и любого HID write; затем проверяется обязательная настройка с той generation, которая была захвачена перед proof validation. Stream и WS сохраняют повторную проверку generation/session на протяжении соединения и гарантированное освобождение input. Middleware HTTP не считается защитой WebSocket.

Reachability остаётся прежней:

| Путь клиента | Допуск и разрешённые действия |
|---|---|
| Recovery AP: `http://192.168.4.1/` при фактически активном AP | Существующая observed AP/source policy; factory password-change capability, затем authenticated setup/retry; управление только после verification |
| Infrastructure LAN: текущий HTTPS origin устройства | Factory first claim только при допустимых наблюдаемых interface/prefix; после замены пароля setup до verification; рабочее управление только после verification |
| Tailnet HTTPS origin | Factory first claim запрещён; существующая обычная session/credential policy сохраняется |
| Loopback maintenance | Только существующие точечные исключения; не новое публичное управление |
| Любая сеть после успешной verification и временной потери Tailscale | Рабочая LAN не выключается, process-local verification latch не сбрасывается только из-за outage |

Single-radio AP/client switching, DHCP deadlines и recovery watchdog вообще не изменяются и не испытываются отключением сети в этом change.

### 4. Один runtime и явные test seams

`settings`, `state_store`, `auth`, `sessions`, `login_limiter`, `network`, `tailscale`, `helper`, `video`, `hid`, verification latch и input lock/activity имеют одного владельца — `api.runtime`. Ни router, ни composition не копируют mutable values через `from ... import ...`. Security/helpers читают текущие runtime attributes, в том числе при intentional monkeypatch и concurrent credential rotation.

Test fixtures patch-ят владельца состояния либо `api.access`/конкретный handler, а не бывший `app` facade. Assertions на CSRF, factory restrictions, malformed Origin, cookie precedence над Basic, validation secrecy, concurrent rotation, restart latch reset, stream revocation и WS release не удалять и не ослаблять. Новые runtime paths для web assets проверяются отдельным read-only fixture; installed release layout не меняется.

### 5. Исполняемая архитектурная проверка

Новый unittest входит в обычный native test discovery. Он сравнивает полный ASGI HTTP/WebSocket route inventory с baseline, включая aliases и методы; запрещает duplicates/missing/extra routes, неправильных владельцев и обход через прямой `app` handler. AST/import checks запрещают обратные imports из shared modules, route declarations в composition/shared runtime и shadow copies mutable state.

Негативные fixtures проверки используют source strings/disposable tree с гарантированной очисткой: missing/extra/duplicate route, неверный владелец, перенос setup-имени с operational authority в onboarding, comment-shadowed forbidden import и реальный обратный import. Проверка должна падать по ожидаемой причине, а не из-за syntax error; валидный baseline и финальное дерево должны проходить. Отдельные request tests доказывают фактические deny/admit состояния и отсутствие helper/HID/video side effects при deny; структура каталогов не заменяет security assertions.

## Risks / Trade-offs

- [Неправильный relative asset root после переноса] → проверка всех трёх assets на Pi и served hash readback после установки.
- [Дублирование latch/locks или stale imported globals] → единственный runtime owner, tests на shared identity и credential rotation; никакого module aliasing.
- [Старые mocks перестают перехватывать вызов и дают ложный GREEN] → явно patch-ить нового владельца и сохранить mutation/race assertions и expected call counts.
- [Alias случайно получает setup admission] → exact route/authority inventory плюс отрицательные pre-verification запросы ко всем control routes и WS.
- [Чрезмерный refactor] → только перенос ответственности, минимальные imports/wiring/test seam edits; без переписывания auth, frontend и helpers.
- [Новая установка перезапускает процесс и сбрасывает latch] → существующая process-local семантика явно сохраняется; после рестарта пользователь проходит verification заново, без сброса credentials/сетей.

## Migration Plan

1. После единого approve зафиксировать native RED архитектурного теста на монолите; выполнить refactor до GREEN.
2. На Orange Pi выполнить все Python tests, frontend suite, syntax/diff checks, negative checker fixtures и независимое read-only security review.
3. При успешной проверке commit на Pi, publish через уже разрешённый workstation transport без изменения dirty checkout; проверить точный remote SHA и относящиеся к нему CI results, если workflow существует.
4. Установить immutable revision только существующим staged installer; sudo при необходимости вводится пользователем только в настоящем SSH TTY. До нового privileged действия повторно проверить доступность authorization.
5. Проверить pointer/release SHA, active services, loopback health, exact served asset hashes и прежний TLS fingerprint; отдельно записать read-only client LAN smoke и фактическую доступность setup страницы. Не заявлять разрешение незавершённых LAN/Tailscale/hardware gates только по loopback.
6. При проблеме activation применять существующий staged rollback к предыдущему immutable release, не заменять checkout/live pointer вручную. Ни install, ни rollback не сбрасывает account, Wi-Fi или Tailscale.
7. Архивировать только refactor change после его native/review/deployment критериев. `add-wifi-onboarding-and-safe-remote-access` оставить открытым: реальная radio/external/user-flow приёмка этим refactor не доказана.
