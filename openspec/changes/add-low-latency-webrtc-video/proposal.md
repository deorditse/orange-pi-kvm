# Proposal

## Why

На медленной сети текущий MJPEG/TCP поток накапливает мегабайты очереди: в read-only снимках оценка опустошения одной очереди0,8–1,6с. Пользователь просит рабочий удалённый ввод при ограниченной сети, без лишних relay и с приоритетом свежего изображения, включая UDP-транспорт.

## What Changes

- Уточнение владельца после доставки artifacts2026-12-14: начать оптимизацию, скорость отклика важнее качества; strict-direct режим не делает TURN/TCP/MJPEG fallback автоматически. Добавить проверенный `AGENTS.md` с bootstrap с нуля и проверить/опубликовать accepted изменения в main. Это разрешение не включает обход корпоративной VPN policy.
- Основное удалённое видео — защищённый WebRTC/SRTP по UDP внутри Tailscale, H.264 baseline без B-frames, короткий GOP и адаптация профиля к каналу. MJPEG остаётся явно обозначенным резервным режимом, в том числе для LAN без клиента Tailscale, а не скрытым «быстрым» fallback.
- Отбрасывать устаревшие сырые кадры до кодирования; ограничить очереди, запрашивать keyframe для восстановления, а не воспроизводить накопившееся прошлое.
- Сохранить отдельный надёжный WSS для клавиш/кнопок/release; не заменять их самодельным UDP. Объединять только движения мыши с ограничением очереди, не теряя суммарное смещение и порядок кнопок. DataChannel для ввода — вне этого первого изменения.
- Предпочесть отдельный MediaMTX ARM64 media worker и существующий FFmpeg вместо внедрения несовместимых новых Python-библиотек в Python3.9 приложения. Версию/хеши и фактическую совместимость проверить до внедрения; ОС и системный Python не обновлять.
- Оставить nginx на плате для HTTPS/auth/signalling; это не внешний relay. Не использовать VPS, TURN, публичный STUN, Funnel, открытый backend8000 или port forwarding. Выдача media session — только через существующие server auth/setup/generation gates.
- Показать простой режим «Авто», транспорт и безопасную причину деградации в подробностях. Не заявлять отсутствие стороннего VPN: сейчас Tailscale peer direct, но его underlay идёт через GlobalProtect. Политики GlobalProtect и маршруты клиента не менять без отдельного разрешённого scope.

## Capabilities

### New Capabilities

- `low-latency-video`: authenticated UDP media sessions, bounded freshness, adaptive profiles, reliable input isolation и измеримая проверка на ограниченном канале.

### Modified Capabilities

Канонических specs в проверенном inventory нет. Существующие незавершённые security/setup/TLS требования остаются обязательными; это расширение operational media после verification, не обход первого этапа. Предложенная отдельно новая страница настроек не считается автоматически одобренной.

## Impact

Затрагиваются video worker/pipeline, защищённые signalling/session handlers в `api/control.py`, browser media consumer, systemd/installer/update policy с новым pinned media resource, native/frontend/browser tests и новый корневой `AGENTS.md`. API auth, credential storage, Wi-Fi, Tailscale identity и HID descriptors сохраняются.

Фактические discovery данные: карта345f:2109 через Host-плату, MJPEG720p30, Python3.9.2,4CPU/~2GiB RAM. Синтетический libx264 ultrafast/zerolatency тест60кадров при20fps и1,5Mbit/s на одном low-priority thread:480p3,11×,720p1,22× realtime; это не реальный decode+encode+WebRTC benchmark и не обещание задержки. Hardware H.264 encoding не подтверждено.

Перед production обязательны isolated feasibility на Pi, ограничения ресурсов и measured weak-network matrix. При неуспехе — сохранить работающий MJPEG и сообщить blocker, не менять архитектуру или ОС молча. Запрашивается единый approve на реализацию/проверку/commit/push/immutable delivery и archive после собственной приёмки. Не включены client VPN bypass, смена USB-ролей, Gitea и закрытие прежних физических/TLS gates без доказательств.
