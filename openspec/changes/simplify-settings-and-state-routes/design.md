# Design

## Context

См. `proposal.md`. Используются существующие vanilla JS/HTML/CSS, FastAPI и nginx. `api/common.py` отдаёт shell только для `/`, `/app.js`, `/style.css`; `web/app.js` переключает DOM-панели, но не URL. `acceptSession()` принудительно открывает KVM-панель, а polling обновляет общие блоки — эти места нельзя механически совместить с deep links.

Сервер уже владеет auth/restricted-session, credential generation и connection setup/verification; новые UI paths не становятся источником авторизации. Source TLS contract и его readiness сохраняются. Установленный старый UI на фото и изменённый Pi checkout — разные состояния.

## Goals / Non-Goals

**Goals:** короткие тематические экраны; настоящий pathname и история; прямое открытие после refresh; один router/render owner; формы и асинхронные ответы не перескакивают между разделами; прежние защищённые возможности остаются доступны.

**Non-Goals:** React/SPA framework, новые API/WS, отдельный backend для каждой HTML-страницы, исправление физического capture, USB role switching, изменения маршрутов/VPN/DNS клиента, автоматическая авторизация Tailscale или ослабление TLS. Не делать фальшивое видео или «успешную» регистрацию вместо исправления реального backend-сбоя.

## Decisions

### 1. Configure surface: список, не dashboard

Оставить текущую спокойную тёмную палитру и шрифт, без карточек-метрик, декоративных иконок и нового дизайн-фреймворка. `/settings` содержит четыре строки с коротким текущим состоянием и переходом: Wi-Fi, удалённый доступ, логин и пароль, устройство. Никаких раскрытых форм, ID операций, версии Git и многоабзацной инструкции на этом экране.

В шапке после обязательной смены пароля — компактные Wi-Fi/SSID и Tailscale/tailnet indicators; длинные IP/IPv6 переносятся в подробности сети, а статус HID показывается только на экране управления. Состояния отличаются словами, не одним цветом. Touch targets не меньше44px; нормальная клавиатурная навигация, visible focus, `aria-current`, фокус заголовка при осмысленном переходе.

### 2. Таблица маршрутов и содержимого

| Path | Обычное содержимое |
|---|---|
| `/` | Экран, понятная причина отсутствия изображения, явное подключение/отключение и fullscreen |
| `/settings` | Четыре строки-раздела и возврат на экран |
| `/network` | Текущая сеть и «Изменить сеть»; после явного действия список сетей, пароль и подключение |
| `/remote` | Наблюдаемые Tailscale и HTTPS; подключение только когда нужно; собственная доверенная ссылка, открыть/скопировать только при ready |
| `/account` | Смена логина/пароля с текущими credentials и прежними security checks |
| `/device` | Имя платы; закрытый раздел «Дополнительно»: диагностика, видео, обновления, подтверждаемые restart/reboot |
| `/login` | Обычный вход без protected status |
| `/password` | Только обязательная первичная замена пароля |
| `/setup/network` | Серверный Wi-Fi этап setup |
| `/setup/update` | Серверное обновление приложения, не ОС |
| `/setup/remote` | Авторизация платы в Tailscale |
| `/setup/verify` | Клиентская инструкция и явная серверная проверка, включая TLS readiness |

Подстраницы настроек имеют «← Настройки», menu — «← Экран». Неверифицированному аккаунту эти переходы не открывают operational settings: отображается и записывается только разрешённый сервером setup path.

### 3. History API вместо hash и catch-all

Использовать существующий JS с небольшой явной таблицей routes. Внутренние ссылки — настоящие same-origin `href`; обычный click использует pushState, Back/Forward — popstate. Modifier-click/open-in-new-tab остаётся браузерным. Начальная загрузка, auth redirect и переход к обязательному server setup step используют replaceState, без накопления одинаковых страниц. Уже разрешённый pathname сохраняется при polling и возобновлении сессии.

Сначала получить session и authoritative setup; до этого не показывать protected DOM и не запускать stream/input. Принудительный gate всегда сильнее pathname. Исчезновение remote связи после успешной verification не отзывает рабочий LAN latch. При сетевой ошибке не выдумывать новый setup state и не сбрасывать выбранную страницу.

Разрешить отдачу общего no-store shell только для перечисленных UI paths и прежних assets. Общий явный UI allowlist используется согласованно handler-ами и auth middleware. Не добавлять `/{path:path}`: неизвестные UI paths и `/api/...`, `/ws/...`, отсутствующие assets, кодированные обходы и неожиданные методы не должны отдавать index вместо ошибки. Проверять прямые запросы и через ASGI, и через настоящий nginx. Existing `/` links продолжают работать через state resolver.

### 4. Асинхронное владение и lifecycle

Navigation revision дополняет прежний auth epoch: поздний scan/POST/clipboard response от покинутой страницы не меняет другой form/route и не возвращает старую сессию. Общая status projection обновляется single-flight; polling не переоткрывает меню/формы и не создаёт entries истории. Нельзя повторно отправить mutation через Back/Forward, refresh или auto-render.

При уходе с KVM: release-all, закрытие input/CAD каналов и pointer lock по прежнему контракту; возвращение на `/` не подключает ввод автоматически. Вне KVM скрываются/снимаются image stream consumers, без перенастройки video worker. Ctrl+Alt+Del и release-all остаются доступными на рабочем экране, а не теряются за страницей, которая разрывает управление.

Пароли, auth keys, CSRF/session tokens не попадают в URL, query, history.state или browser storage. Секретные поля очищаются при submit/уходе/logout; несекретные draft поля не перезаписываются polling. После credential rotation — прежнее завершение старых сессий и вход заново.

### 5. Короткие состояния, правдивые ошибки

Wi-Fi: warning о потере соединения показывается в контексте явной замены; результат — «Подключено», «Подключение…», «Не удалось подключиться», «Результат пока неизвестен». Unknown после обрыва не превращается в успех. ID/addresses/recovery instructions доступны в подробностях; их нельзя удалить из самого механизма восстановления.

Tailscale Running не равен HTTPS ready и не равен доступу с другого устройства. При уже подключённой плате нет основной кнопки повторной регистрации; «Как подключиться с другого устройства» раскрывает короткую инструкцию. Неактуальный результат прежней попытки не подменяет свежую наблюдаемую связь; настоящий отказ последнего явного действия остаётся ошибкой с безопасными подробностями. Старый `Privileged action failed` не лечится простым переименованием статуса. Невалидная/просроченная/чужая TLS projection не даёт active href/copy.

### 6. Reachability matrix

| Сеть платы | Доступ к UI | Credentials / ограничения |
|---|---|---|
| Recovery AP действительно активна | `http://192.168.4.1/login`, далее разрешённый setup path | Сохранённые credentials панели; factory только при допустимом first login; HTTP exception только для настоящего isolated AP |
| Infrastructure Wi-Fi, setup не завершён | Локальный HTTPS адрес платы + server setup path | Сохранённые credentials; нет operational API/stream/input |
| Wi-Fi, ранее верифицировано, Tailscale/TLS временно недоступны | Локальный HTTPS адрес + settings paths | Прежний LAN latch сохраняется; remote ссылка недоступна |
| Wi-Fi и own tailnet trusted TLS ready | Own certified FQDN + те же paths | Обычный отдельный вход на origin; browser route клиента остаётся отдельной проверкой |

Адрес AP не означает, что AP сейчас вещает. Wi-Fi и AP не обещаются одновременно на одной радиокарте. Никаких radio handoff во время browser fixtures. Наблюдавшийся конфликт маршрута100.64/10 на Mac не исправляется этим изменением.

## Risks / Trade-offs

- Deep link обходит прежний UI allowlist → explicit shell routes и полная auth/setup negative matrix; HTML shell не является доступом к данным.
- Back оживляет HID или старый POST → lifecycle tests, no side effects on navigation, auth+navigation ownership.
- Упрощение прячет нужный recovery путь → warning по действию и подробности сохраняются, backend не меняется.
- Новая UI-разметка поверх dirty TLS source → свежий manifest/full suite/review, не переносить прежние totals. Partial `test_tls_nginx_proxy.py` отдельно проверить прежде чем считать завершённым.
- Слишком много верхних страниц → только четыре settings-раздела; видео/обновления/обслуживание сгруппированы в device advanced.

## Migration Plan

1. После единого approve зафиксировать hashes утверждённых планов и источник baseline. Уточнить прежнюю active-spec формулировку единого settings entry point без удаления сценариев.
2. RED tests для deep links/history/state gates и нового минимального содержимого; небольшая router/DOM реализация на Pi, без смены API URLs.
3. Native security/deep-link tests, frontend history/async/lifecycle tests, literal browser matrix, independent review и новый source binding. Не запускать приложение/tests из Mac-копии.
4. Опубликовать exact accepted revision через существующий разрешённый канал, сохранить read-only device key и грязный Mac checkout; staged immutable installer с root только в настоящем SSH TTY. Этот UI approve не заменяет владельца при вводе sudo и не расширяет прежний CT/domain consent.
5. Проверить pointer/assets/health, прямые UI paths и browser state на установленной версии. Rollback — прежняя согласованная installer transaction, без сброса credentials/сетей. Archive только после доказанных UI критериев; TLS/physical gates остаются отдельными.
