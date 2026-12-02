# Orange Pi KVM: точка доступа, Wi‑Fi и внешний доступ — Implementation Plan

> **For Hermes:** сначала оформить и строго проверить OpenSpec change; реализацию начинать только после единого approve.

**Goal:** реализовать готовый к чистой установке IP‑KVM для Orange Pi Zero 2W (H618), который после подачи питания создаёт USB HID keyboard/mouse, показывает HDMI capture в браузере, подключается к Wi‑Fi и Tailscale, а при отсутствии сети не позднее 90 секунд включает setup-точку доступа.

**Architecture:** сохранить FastAPI и Linux USB gadget, но разделить web, video, HID, Wi‑Fi/setup portal и Tailscale на отдельные systemd units с явными зависимостями и восстановлением после ошибок. Управление Wi‑Fi делегировать NetworkManager через `nmcli`; первый прототип использует MJPEG, если WebRTC существенно увеличит объём и риск первой версии. Внешний доступ выполняется только через Tailscale или доверенную локальную сеть, без VPS и публичного проброса порта.

**Tech Stack:** Orange Pi Zero 2W (H618), Debian/Armbian, Linux 6.1+, NetworkManager/`nmcli`, Python 3.11, FastAPI, systemd, Linux USB gadget/configfs, ffmpeg/v4l2, Tailscale.

---

## 1. Текущий контекст

В репозитории уже реализованы:

- FastAPI-сервис и Basic Auth: `src/opikvm/app.py`, `src/opikvm/auth.py`;
- статус HID/video/UDC: `GET /api/status`;
- HID-клавиатура и относительная мышь: `src/opikvm/hid.py`;
- USB gadget setup: `scripts/setup_hid_gadget.sh`;
- HDMI USB capture → MJPEG: `src/opikvm/video.py`;
- веб-экран и передача клавиатуры/мыши: `web/index.html`, `web/app.js`;
- автозапуск через systemd;
- reverse SSH tunnel как существующий код, который в целевой конфигурации заменяется Tailscale.

Главный отсутствующий блок — первичная настройка Wi‑Fi и автоматический fallback в режим точки доступа.

OpenSpec в репозитории пока не инициализирован. Это должно быть отдельным первым шагом следующей, уже не plan-mode, фазы.

## 2. Простая целевая схема

### Обычная загрузка

1. `opikvm-gadget.service` создаёт USB HID keyboard/mouse.
2. NetworkManager пытается подключиться к сохранённому Wi‑Fi.
3. Если соединение появилось, Orange Pi остаётся Wi‑Fi-клиентом.
4. `opikvm.service` открывает KVM по адресу платы, например `http://orangepizero2w.local:8000/` или по её LAN/VPN IP.
5. Для внешней сети Tailscale даёт приватный адрес без проброса портов роутера.

### Нет сохранённого или доступного Wi‑Fi

1. После короткого тайм-аута отдельный сервис включает hotspot.
2. SSID: `OrangePi-KVM-Setup`.
3. Пароль WPA2 точки доступа: `12345678` только для первичной настройки.
4. Плата получает фиксированный адрес `192.168.4.1/24`.
5. Пользователь подключается телефоном/ноутбуком и открывает `http://192.168.4.1/`.
6. Вход в setup-панель: `123` / `123` только до завершения onboarding.
7. Пользователь выбирает Wi‑Fi, вводит пароль, задаёт новый логин/пароль панели и hostname, затем подключает Tailscale через auth key либо ссылку авторизации.
8. Сохранение запрещено, пока стандартный пароль панели не заменён.
9. После успешной проверки hotspot выключается, плата подключается к выбранному Wi‑Fi и запускает Tailscale.
10. При неудаче hotspot остаётся или восстанавливается, чтобы не потерять доступ.

> `localhost`/`127.0.0.1` на телефоне или ноутбуке означает само клиентское устройство, а не Orange Pi. Для первичной настройки используется `192.168.4.1`.

## 3. Границы первой версии

Сделать только необходимое:

- автоматический Wi‑Fi client → fallback hotspot;
- просмотр состояния сети, HID, HDMI capture и внешнего доступа;
- сканирование доступных Wi‑Fi сетей;
- сохранение SSID/пароля через NetworkManager;
- безопасное восстановление hotspot при ошибке подключения;
- смена логина/пароля веб-интерфейса;
- hostname устройства;
- Tailscale через одноразовый/ограниченный auth key или интерактивную ссылку авторизации;
- полноэкранный KVM, настройка resolution/FPS/quality, restart сервисов и безопасная перезагрузка;
- локальная команда сброса сети и возврата в setup mode;
- отдельные systemd units для HID, web, video, Wi‑Fi/setup portal и Tailscale;
- установка и проверка на `orangepi@orangepizero2w`.

Не включать в первую версию:

- прямой публичный порт 8000;
- собственный VPN-сервер;
- облачный аккаунт или центральный сервер;
- обязательный WebRTC в первом прототипе, если MJPEG проходит критерии задержки и стабильности;
- reverse SSH/VPS как целевой способ внешнего доступа;
- управление питанием целевого компьютера без отдельного аппаратного интерфейса.

## 4. OpenSpec-фаза

### Task 1: Инициализировать OpenSpec

**Objective:** добавить OpenSpec без изменения поведения приложения.

**Commands:**

```bash
cd /path/to/orange-pi-kvm
openspec init --tools codex
openspec list --json
openspec context --json
openspec list --specs --json
```

**Verification:** OpenSpec определяет корень текущего репозитория; созданный config прочитан и не содержит ошибок.

### Task 2: Создать change

**Change name:** `add-wifi-onboarding-and-safe-remote-access`

**Commands:**

```bash
openspec new change "add-wifi-onboarding-and-safe-remote-access"
openspec status --change "add-wifi-onboarding-and-safe-remote-access" --json
```

Создать в порядке, который вернут `openspec instructions`:

- proposal;
- capability specs;
- design;
- tasks.

Предлагаемые capabilities:

- `wifi-onboarding`;
- `fallback-access-point`;
- `device-status-and-settings`;
- `safe-remote-access`;
- `video-stream-control`;
- `service-lifecycle-and-recovery`.

**Acceptance requirements:**

- setup hotspot `OrangePi-KVM-Setup` появляется не позднее 90 секунд после чистой установки/загрузки, если клиентское Wi‑Fi-соединение не установлено;
- hotspot принимает пароль `12345678`, а setup UI доступен по `http://192.168.4.1/`;
- setup UI принимает `123`/`123` только до первого успешного сохранения и требует заменить пароль;
- пароль Wi‑Fi не возвращается API и не попадает в журналы;
- новая сеть активируется только после проверки, а ошибка не блокирует повторную настройку;
- KVM не публикуется напрямую в интернет;
- Tailscale настраивается auth key либо интерактивной login URL и предоставляет Tailnet IP/MagicDNS;
- HID, capture, Wi‑Fi, Tailscale и состояние подключения управляемого компьютера показываются отдельно;
- доступны полноэкранный режим, resolution/FPS/quality, restart сервисов и безопасная reboot-команда;
- позднее подключение capture/USB target не требует ручного перезапуска всей системы;
- после перезагрузки сохраняются настройки и автоматический выбор режима;
- systemd восстанавливает сервисы после временных ошибок.

**Validation:**

```bash
openspec validate "add-wifi-onboarding-and-safe-remote-access" --strict
openspec status --change "add-wifi-onboarding-and-safe-remote-access"
```

После строгой проверки запросить один approve на реализацию, тестирование, commit/push, установку на Orange Pi и archive после полной проверки.

## 5. План реализации после approve

### Task 3: Добавить модель состояния сети

**Files:**

- Create: `src/opikvm/network.py`
- Modify: `src/opikvm/config.py`
- Test: `tests/test_network.py`

**Behavior:**

- безопасная обёртка над `nmcli` без `shell=True`;
- получение режима `client/hotspot/disconnected`;
- текущие SSID, IP, интерфейс, качество сигнала;
- список сетей без секретов;
- структурированные ошибки и тайм-ауты.

**TDD checks:** парсинг вывода `nmcli`, отсутствие пароля в возвращаемой модели, обработка недоступного NetworkManager.

### Task 4: Реализовать fallback hotspot

**Files:**

- Create: `scripts/manage_wifi.sh` либо минимальный Python CLI в `src/opikvm/network.py`
- Create: `systemd/opikvm-network.service`
- Modify: `scripts/install.sh`
- Modify: `scripts/uninstall.sh`
- Test: `tests/test_network.py`

**Behavior:**

- подождать клиентское соединение ограниченное время;
- если его нет — активировать заранее созданный NetworkManager connection profile;
- SSID `OrangePi-KVM-Setup`, WPA2 password `12345678`, адрес `192.168.4.1/24`;
- HTTP setup panel слушает порт 80 в setup mode;
- идемпотентный повторный запуск;
- никогда не отключать рабочий клиентский профиль до подготовки fallback;
- при ошибке подключения вернуть hotspot.

**Verification:** unit tests плюс интеграционные команды `nmcli connection show`, `ip addr`, `systemctl status` на Orange Pi.

### Task 5: Добавить API настроек сети

**Files:**

- Modify: `src/opikvm/app.py`
- Create: `src/opikvm/schemas.py` при необходимости
- Test: `tests/test_app.py`

**Endpoints:**

- `GET /api/network/status`;
- `GET /api/network/scan`;
- `POST /api/network/connect`;
- `POST /api/network/hotspot` для ручного возврата в setup mode;
- `POST /api/settings/credentials` для обязательной смены `123`/`123`;
- `POST /api/settings/hostname`;
- `GET/POST /api/tailscale/*` для статуса, auth key и login URL;
- `GET/POST /api/video/settings`;
- `POST /api/system/services/{name}/restart` по allowlist;
- `POST /api/system/reboot` с подтверждением.

**Security:**

- все endpoints требуют текущую авторизацию, кроме отдельно спроектированного first-boot flow;
- пароль Wi‑Fi принимается только POST body;
- пароль не возвращается, не логируется и не включается в exception text;
- изменения выполняются через узкий root-helper или polkit rule, а не запуском всего FastAPI от root;
- валидация SSID, длины пароля и допустимых операций.
- стандартные `123`/`123` действуют только в setup mode; после onboarding их использование отклоняется;
- Tailscale auth key не сохраняется после успешного `tailscale up`, если CLI не требует иного;
- hostname, service name и video settings проверяются по строгим allowlist/range правилам.

### Task 6: Добавить простую страницу настройки

**Files:**

- Modify: `web/index.html`
- Modify: `web/app.js`
- Modify: `web/style.css`

**UI:**

- вкладки/блоки «KVM», «Сеть», «Статус» без SPA-фреймворка;
- setup wizard: Wi‑Fi, новые credentials, hostname и Tailscale;
- текущий режим, SSID, IP, hotspot SSID, Tailscale IP/MagicDNS и login URL;
- кнопка сканирования Wi‑Fi;
- форма SSID/password;
- fullscreen;
- resolution/FPS/quality controls;
- статусы HID, capture, Wi‑Fi, Tailscale и USB target (`UDC configured` как проверяемый proxy);
- allowlisted restart controls и безопасная reboot-кнопка с подтверждением;
- предупреждение перед переключением сети;
- понятный результат: подключено, не удалось, hotspot восстановлен;
- пароль никогда не отображается повторно.

### Task 7: Обновить установку

**Files:**

- Modify: `scripts/install.sh`
- Modify: `scripts/diagnose.sh`
- Modify: `scripts/uninstall.sh`
- Modify: `README.md`
- Create/Modify: `systemd/opikvm-network.service`
- Possibly Modify: `systemd/opikvm.service`

**Install flow:**

- проверить наличие NetworkManager и Wi‑Fi-интерфейса;
- установить/включить нужные пакеты;
- создать hotspot profile `OrangePi-KVM-Setup` / `12345678` / `192.168.4.1`;
- создать first-boot credentials `123`/`123` и флаг незавершённого onboarding;
- вывести SSID, первичный пароль и URL настройки;
- сохранить секреты с правами root-only;
- включить сервисы в правильном порядке;
- не ломать SSH-соединение во время первоначальной установки без явного предупреждения.

### Task 8: Добавить безопасный внешний доступ

**Only supported external path in v1:** Tailscale.

- Установщик ставит Tailscale, но не содержит ключей и не публикует устройство автоматически.
- Setup UI поддерживает auth key и интерактивную login URL.
- KVM остаётся на локальном порту; доступ разрешается через tailnet IP/DNS.
- Не включать публичный Funnel.
- Существующий reverse SSH код удалить либо явно вывести из установки, чтобы архитектура не обещала два конкурирующих пути.
- Документация должна запрещать port-forwarding KVM-порта на роутере.

### Task 9: Проверить на Orange Pi

**Target:** `orangepi@orangepizero2w`.

Перед установкой собрать read-only baseline:

```bash
uname -a
cat /etc/os-release
ip -br link
ip -br addr
nmcli general status
nmcli device status
ls /sys/class/udc
v4l2-ctl --list-devices
```

Затем установить проект и проверить:

1. сервисы стартуют после reboot;
2. `/dev/hidg0` и `/dev/hidg1` существуют;
3. целевой компьютер видит USB keyboard/mouse;
4. HDMI capture определяется и показывает поток;
5. без сохранённого Wi‑Fi hotspot появляется не позднее 90 секунд;
6. клиент подключается к `OrangePi-KVM-Setup` паролем `12345678` и открывает `http://192.168.4.1/`;
7. корректный Wi‑Fi подключается и переживает reboot;
8. неверный пароль не уничтожает hotspot-доступ;
9. стандартные web credentials нельзя оставить после onboarding;
10. Tailscale auth key и login URL flows проверены, а Tailnet IP/MagicDNS открывает KVM только после авторизации;
11. fullscreen, video settings, service restart и safe reboot работают;
12. позднее подключение capture и USB target отражается в статусе без переустановки;
13. прямого публичного KVM-порта нет.

### Task 10: Полная проверка и доставка

**Local:**

```bash
python3 -m unittest discover -s tests -v
```

Дополнительно:

- shell syntax checks для изменённых `.sh`;
- systemd unit verification;
- OpenSpec strict validation;
- ручная проверка браузера;
- reboot test на реальной Orange Pi;
- проверка потери/восстановления Wi‑Fi;
- проверка отсутствия секретов в API, process list и journal.

После подтверждённого результата:

- отметить только реально проверенные OpenSpec tasks;
- commit/push, если remote будет настроен;
- архивировать change только после прохождения реальной hardware matrix.

## 6. Риски и решения

- **Wi‑Fi может управляться не NetworkManager.** Сначала проверить `nmcli`; если используется `systemd-networkd`/`wpa_supplicant`, не смешивать менеджеры, а скорректировать OpenSpec design.
- **Переключение Wi‑Fi оборвёт SSH.** Установка должна заранее создать fallback profile и предупреждать перед активацией.
- **Плата может иметь только один Wi‑Fi-интерфейс.** Первая версия использует либо client, либо AP, не оба одновременно.
- **Captive portal auto-popup нестабилен.** Гарантированный путь — фиксированный URL `http://192.168.4.1/`; DNS/HTTP detection endpoints добавлять только если они не задерживают критерий 90 секунд.
- **Web Basic Auth по обычному HTTP виден внутри локальной сети.** Для внешнего доступа использовать VPN; HTTPS на самой плате можно вынести в следующий change.
- **FastAPI не должен работать от root.** Привилегированные сетевые действия ограничить helper/polkit/systemd-механизмом.
- **MJPEG может быть тяжёлым через мобильную сеть.** Сначала оставить текущий простой поток; WebRTC/H.264 — отдельный change после измерений.

## 7. Зафиксированные требования для OpenSpec

1. Внешний доступ — **Tailscale**, без VPS и публичного port forwarding.
2. Setup network — `OrangePi-KVM-Setup`, password `12345678`, URL `http://192.168.4.1/`.
3. Setup credentials — `123`/`123`, только до обязательной смены при первом сохранении.
4. Один Wi‑Fi-интерфейс работает попеременно в client/AP mode; при ошибке подключения hotspot восстанавливается.
5. Setup hotspot появляется не позднее 90 секунд.
6. Отдельные systemd units: HID gadget, web app, video, Wi‑Fi/setup portal, Tailscale.
7. Первый прототип может использовать MJPEG; переход на WebRTC оформляется отдельным change, если реальная проверка покажет неприемлемую задержку/нагрузку.
8. `UDC configured` используется как программно проверяемый признак подключения управляемого компьютера; физическое распознавание HID подтверждается hardware acceptance test.

Перед OpenSpec authoring остаётся проверить на реальной плате только фактический сетевой стек (`NetworkManager` либо другой manager), имя Wi‑Fi-интерфейса, UDC и доступность USB host для capture.
