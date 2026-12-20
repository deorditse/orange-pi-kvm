# Design

## Context

См. proposal и read-only latency report2026-12-14. MJPEG/TCP сохраняет каждый JPEG и может задерживать визуальный отклик при переполнении TCP очереди, даже если отдельный input WSS не заполнен. Наличие nginx loopback не объясняет секунды очереди, а direct Tailscale ping не доказывает обход GlobalProtect underlay.

## Goals / Non-Goals

**Goals:** свежее изображение вместо накопления прошлого, адаптация к1–5Mbit/s, direct encrypted UDP media внутри tailnet, сохранение надёжного безопасного ввода и работающего LAN fallback.

**Non-Goals:** сырой UDP для клавиш; UDP DataChannel input; H.265/новый frontend framework; публичный KVM/relay/STUN/TURN/Funnel; отключение GlobalProtect/изменение клиентских routes; смена ОС/Python/USB descriptors; гарантированная нулевая задержка. Уменьшение физического RTT и задержки самой карты вне возможностей приложения.

## Decisions

### Transport and compatibility

Использовать отдельный MediaMTX ARM64 worker для WebRTC H.264. FFmpeg выполняет необходимое кодирование, MediaMTX сам не превращает MJPEG в H.264 и не получает обещанную adaptive bitrate автоматически. Профилями управляет приложение. Прежде чем включать transport по умолчанию, проверить pinned release/license/checksum/API, DTLS/session revocation и реальный decode+encode+browser путь на Pi. Если этот provider не удовлетворяет контракту — остановиться с сохранением MJPEG, а не молча перейти к другому стеку.

Почему не сразу aiortc в текущей venv: официальная PyPI metadata на2026-12-14 сообщает Python>=3.11 для текущего aiortc1.17.2, тогда как приложение3.9.2; совместимые старые wheels существуют, но без отдельной security/runtime оценки их не добавлять ради удобства. Список FFmpeg encoders не доказывает аппаратный H.264 encoder. Синтетический60-frame libx264 тест — только положительный предварительный сигнал.

### Data path and exposure

```text
UVC → существующий единственный capture producer
    → bounded latest-frame media feed → H.264 encoder → localhost publish → MediaMTX
    → DTLS/SRTP UDP через Tailscale → browser video
browser input → существующий отдельный same-origin WSS → HID
browser signalling → HTTPS nginx → protected control API → loopback media API
```

Не открывать UVC вторым конкурирующим процессом. Отдельный feed с доступом не шире уже существующей video-device boundary; не добавлять media worker в группы, дающие credentials/HID. Feed и media API не являются сетевым неавторизованным stream endpoint. Existing MJPEG producer/fallback сохраняются, но browser не получает параллельно два полноценных потока.

Новый media worker не получает runtime.env/state credentials, не пишет HID и не выполняет arbitrary argv. Config содержит только bounded public profiles и fixed loopback endpoints; publish/session secrets — opaque, nonlogged и с минимальным lifetime. Control/admin/publish HTTP endpoints слушают только loopback. WebRTC UDP — один фиксированный порт8189, bind только на свежий собственный tailnet IPv4, проверка конфликтов до активации. Если tailnet address отсутствует — media недоступно, но web/LAN/MJPEG не выключаются. Нет bind0.0.0.0, public candidate, public STUN/TURN или port forwarding. TCP/DERP/MJPEG fallback не обозначается как direct UDP.

### Session authority

Signalling/session PATCH/DELETE — через control admission: auth, restricted-session, setup latch, Origin/CSRF, credential generation. Peer/session ID bound к cookie session и generation; SDP/candidates ограничены размером/типами и допустимым tailnet peer, нет произвольного URL/SSRF forward. Media backend Location не становится произвольным browser destination. Подключение только после серверного допуска, без доверия browser-ready флагам.

Revocation проверяет idle и active media peers, а не только HTTP requests: expiry/logout/credential replacement закрывают соответствующие media sessions через loopback control API не позднее2с; при невозможности отозвать — fail closed для media. Проверить реальные silent peers. Навигация в настройки/выход закрывает browser consumer; input lifecycle остаётся explicit-connect-only, release при blur/уходе. Обычная смена видео профиля не захватывает HID.

### Freshness and adaptation

Уточнение владельца2026-12-14: latency важнее качества. Начальный strict-direct профиль —480p15/0,5Mbit/s; остальные bounded profiles используются только при подтверждённом запасе. При неподтверждённом UDP/relay пути strict mode fail closed, без автоматического TCP/MJPEG переключения; отдельно выбранный legacy режим не называется strict direct. Наличие GlobalProtect underlay остаётся явно неразрешённым для утверждения полного client-to-device no-VPN пути до одобренного исключения.

Raw/pre-encode очередь — не более одного ожидающего кадра, overwrite старого. Ограничить encode/IPC/egress buffers и возраст, а не только число элементов. Не выбрасывать произвольные H.264 reference packets: после рассинхронизации очистить неприменимое состояние и получить IDR. Без B-frames, GOP не длиннее1с, bounded retry/keyframe recovery.

Фиксированные разрешённые стартовые профили:720p20/2Mbit/s,720p15/1Mbit/s,480p15/0,5Mbit/s (это encoder output rates, не произвольное требование к дискретному UVC FPS). При scaling сохранять aspect ratio/letterbox, не искажать координаты экрана. Readable desktop важнее лишнего FPS. В режиме «Авто» feedback по actual loss/RTT/jitter buffer и egress backlog выбирает профиль: быстрый downgrade, повышение только после20с стабильности, не чаще одного switch за5с. При restart encoder — forced keyframe, никаких параллельных неограниченных encoders или многосекундного replay. Client telemetry ограничена и не является security authority.

Оставить WSS для ввода. Mouse movement coalescing суммирует deltas в ограниченном интервале и сохраняет порядок с click/wheel/key/release; нельзя отправить сохранённое движение после release/нового epoch. Очередь движения не растёт, критические key-up/button-up не отбрасываются. Timeout/stale session вызывает release, не delayed replay.

### Reachability and rollback

| Состояние | Разрешённый путь |
|---|---|
| AP или setup не завершён | Только прежние auth/setup; ни WebRTC, ни operational stream/input |
| Verified LAN без Tailscale | Прежний локальный HTTPS и явно выбранный MJPEG fallback |
| Verified tailnet | HTTPS own origin/signalling, UDP media на own tailnet address, отдельный WSS input |
| UDP/media runtime недоступен | Понятная причина и явный fallback; LAN/SSH/auth остаются доступны |

Предыдущий trusted HTTPS контракт сохраняется и принимается отдельно. Existing self-signed IP UI не выдаётся за принятый trusted FQDN. GlobalProtect bypass не входит в эту поставку; оставшийся underlay отмечается честно.

### Verification contract

До default activation: реальный native decode+encode+WebRTC на Pi, one producer, cleanup, CPU/thermal/RAM, service sandbox и installer rollback. Synthetic benchmark не считается browser/HDMI доказательством.

Isolated impairment matrix, не `tc` на maintenance wlan0/tailscale:5Mbit/s/50msRTT/0%loss;2Mbit/s/100ms/1%;1Mbit/s/200ms/3%. Каждая ячейка — три60с прогона и отдельный10min soak в самом медленном режиме. Фиксировать каждый run, не скрывать failed/skip. Контролируемый test source с frame IDs/timestamps должен отдельно измерять presented frame age; stats jitterBufferDelay не равен полной glass-to-glass latency. Критерии: p95 added presentation age поверх половины заданного RTT<=300ms в первых двух режимах и<=500ms в последнем; после2с stall переход к свежему decodable frame<=1с после восстановления; нет линейного роста очереди. Input no-op ACK p95<=заданный RTT+50ms; actual physical HID latency фиксируется отдельно, без отправки реальных клавиш во время network test.

Если критерии не достигнуты, не заявлять завершение и не включать WebRTC default. CPU average<=200% из4cores, RAM без роста, без sustained thermal throttling; при нарушении downgrade/rollback.

## Risks / Trade-offs

Слабый CPU/codec overhead → native feasibility и profiles. New UDP endpoint/session lifetime → отдельный security review, deny-before-gate и actual revocation tests. Renderer buffers → реальные frame-age measurements. Плохой physical RTT/managed VPN → честный отдельный blocker, не скрытое отключение защиты.

## Migration Plan

Корневой AGENTS.md документирует воспроизводимый bootstrap из чистого clone, целевую Debian/ARM64 среду, prerequisites из текущего installer, venv/native/frontend tests, безопасный staged install/recovery, owner-only credential handoff, current-source versus installed-release различие и Git exact-SHA delivery. Не переписывать грязный Mac checkout, не читать секреты и не превращать личные IP/SSH credentials в обязательные portable defaults. Каждую команду сверить с actual scripts/help; внедряемый transport помечать по фактическому выполнению, а не по наличию spec.

После единого approve: isolated feasibility → RED/GREEN media/session/queue tests → bounded provider/installer integration → full source binding/review → exact commit/push → immutable staged install с verified root SSH TTY → ordinary browser/slow-network acceptance. Сохранить credentials/network/SSH и прежний release, rollback всех новых resources/unit links без OS upgrade. Не архивировать при недостигнутых целях и не объявлять закрытыми предыдущие аппаратные/TLS gates.

## Primary research

- MediaMTX official WebRTC-specific features, authentication and Control API: UDP/static listener, H.264/B-frame compatibility and session kick support.
- W3C WebRTC statistics: jitterBufferDelay / jitterBufferEmittedCount, candidate-pair information; не подменяют полный end-to-end benchmark.
- Official PyPI package/version JSON aiortc/PyAV: runtime compatibility checked2026-12-14, пакеты не установлены.
