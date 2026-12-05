# Orange Pi Zero 2W IP‑KVM

IP‑KVM для Orange Pi Zero 2W (H618), Debian/Armbian и Linux 6.1+.

- HDMI OUT управляемого компьютера принимается USB UVC capture-модулем.
- USB0 Orange Pi работает как стандартная HID-клавиатура и относительная мышь.
- Управление выполняется через браузер.
- При отсутствии Wi‑Fi плата автоматически включает setup-точку.
- Удалённый доступ выполняется через Tailscale, без VPS и проброса портов.
- Локальное KVM не требует Tailscale или интернета.
- При загрузке и подключении к сети проверяется `main`; совместимые обновления устанавливаются с проверкой здоровья и откатом.

## Подключение оборудования

```text
Ноутбук/телефон -- Wi‑Fi/LAN/Tailscale --> Orange Pi Zero 2W
                                              |
                                              +-- USB0 Device/HID --> управляемый ПК
                                              |
                                              +-- USB Host <-------- HDMI capture
                                                                       ^
                                                                       |
                                                        HDMI OUT управляемого ПК
```

Mini-HDMI Orange Pi является **выходом**, не HDMI-входом. USB capture подключается к USB Host/USB-A expansion board. USB0 соединяется с управляемым ПК data-кабелем. Питайте Orange Pi отдельным стабильным БП 5 В / 2–3 А.

`/dev/video0` не обязательно карта захвата: встроенный Cedrus — аппаратный кодек, не HDMI-вход. USB-часть capture должна определяться в `lsusb` и через драйвер `uvcvideo`. Если видны только root hubs, проверьте Host-порт, кабель/переходник, питание и сам capture. Приложение не может получить HDMI-кадры от отсутствующего USB-устройства.

USB0 оставляйте в **Device mode для HID**: переключение его в Host уберёт клавиатуру/мышь на управляемом ПК. Capture подключается к USB1 Host через подходящий data-переходник либо к Host-порту expansion board. Питание и разводку кабелей проверяйте по руководству именно Zero 2W; не подменяйте data-переходник кабелем только для зарядки.

## Требования

- Orange Pi Zero 2W;
- Debian/Armbian, Linux 6.1+;
- ядро с `configfs`, `libcomposite` и USB Device Controller;
- NetworkManager;
- USB UVC HDMI capture;
- Python 3, ffmpeg, v4l-utils, nginx;
- исходящий интернет для установки и Tailscale.

## Установка

На Orange Pi создайте чистый Git-клон и выполните:

```bash
git clone https://github.com/deorditse/orange-pi-kvm.git
cd orange-pi-kvm
sudo ./scripts/install.sh
```

Установщик:

- проверяет версию ядра;
- устанавливает зависимости и Tailscale;
- создаёт пользователя `opikvm`;
- устанавливает приложение в `/opt/orange-pi-kvm`;
- создаёт setup-профиль NetworkManager;
- устанавливает nginx на порт 80;
- включает systemd-сервисы HID, сети, видео, web и Tailscale monitor;
- не добавляет Tailscale auth key и не публикует KVM в интернет.

> Рабочий Wi-Fi и SSH сохраняются. Повторная установка сохраняет настройки, данные панели, TLS и Tailscale identity. Для намеренной проверки AP на удалённой плате сначала нужен таймер возврата в известную рабочую сеть. Не проверяйте recovery единственным SSH-сеансом без запасного доступа.

## Первичная настройка

### Как пользоваться

1. Подключите USB0 Orange Pi data-кабелем к управляемому компьютеру — это канал клавиатуры и мыши.
2. Подключите HDMI OUT управляемого компьютера к USB HDMI capture, а capture — к USB Host Orange Pi.
3. Подайте питание на Orange Pi и дождитесь полной загрузки ОС и запуска systemd-сервисов.
4. При первом запуске подключитесь с ноутбука или телефона к `OrangePi-KVM-Setup` и откройте `http://192.168.4.1/`.
5. Укажите Wi‑Fi, новые данные панели и hostname, затем завершите локальную настройку. Логин `123` сохранять нельзя; новый пароль — минимум 8 символов. Tailscale можно подключить позднее через ту же страницу.
6. После настройки открывайте панель по `https://TAILSCALE_IP/`, `https://MAGICDNS_NAME/` или по HTTPS-адресу Orange Pi в доверенной локальной сети.

Setup AP появляется **после загрузки ОС и запуска `opikvm-network.service`**, если нет рабочего сохранённого Wi-Fi, в пределах 90 секунд. Рабочий инфраструктурный профиль, в том числе созданный через `sudo nmtui`, сохраняется даже до завершения onboarding. Отсутствие интернета/Tailscale само по себе не отключает рабочую LAN. WPA2/RSN с CCMP используется без WPA1/TKIP. Одна Wi-Fi-карта работает либо как AP, либо как клиент — постоянная одновременная раздача не предполагается. Recovery AP остаётся стабильным до явного выбора сети или новой загрузки.

Для чистой платы без рабочей сети используется setup AP. Если Wi-Fi уже подключён, используйте LAN HTTPS и безопасный bootstrap ниже. USB0 нужен только для HID. Адрес `localhost` всегда означает устройство, на котором открыт браузер. Страница Orange Pi в setup-сети доступна по адресу `http://192.168.4.1/` только после подключения браузерного устройства к её Wi-Fi.

Если сохранённый Wi‑Fi недоступен, setup-сеть должна появиться не позднее 90 секунд:

```text
SSID: OrangePi-KVM-Setup
Wi‑Fi password: 12345678
URL: http://192.168.4.1/
Panel login: 123
Panel password: 123
```

`127.0.0.1` и `localhost` на ноутбуке означают сам ноутбук. Для Orange Pi в setup-сети используйте `http://192.168.4.1/`.

### Если setup AP не появился

Адрес `192.168.4.1` существует только после запуска профиля `opikvm-setup`. В терминале самой Orange Pi проверьте установку:

```bash
sudo systemctl status opikvm-network nginx opikvm --no-pager
sudo nmcli connection show --active
ip -4 address
```

Если сервисы не найдены, установите проект из его каталога и перезагрузите плату:

```bash
sudo ./scripts/install.sh
sudo reboot
```

Если веб-настройка пока недоступна, Wi‑Fi и Tailscale можно настроить вручную. Пароль Wi‑Fi вводится интерактивно и не помещается в командную строку:

```bash
nmcli device status
nmcli device wifi list
sudo nmcli --ask device wifi connect "ИМЯ_WIFI" name opikvm-client
```

Проверьте адрес и доступ в интернет:

```bash
nmcli connection show --active
ip -4 address
getent hosts login.tailscale.com
```

Установите и авторизуйте Tailscale:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale status
tailscale ip -4
```

Команда `sudo tailscale up` напечатает HTTPS-ссылку авторизации. Откройте её на любом устройстве с интернетом и войдите в тот же Tailscale-аккаунт, который используется на компьютере администратора. После авторизации панель установленного проекта доступна по `https://TAILSCALE_IP/`.

В панели сначала сохраните локальные настройки. После переключения Wi-Fi браузер может потерять соединение: откройте новый LAN IP и войдите новыми данными панели. Результат сетевой операции сохраняется на плате и доступен после переподключения; потеря HTTP-ответа сама по себе не доказывает ошибку или успех. При неверных Wi-Fi-данных восстанавливается предыдущая сеть либо setup AP. Сохранённые новые данные панели действуют и после неудачной смены Wi-Fi.

### Первичная настройка через уже работающую LAN

Откройте `https://LAN_IP_ORANGE_PI/`. `123/123` через LAN намеренно запрещён. Один раз в интерактивной консоли Orange Pi создайте временный токен:

```bash
cd /
sudo env PYTHONPATH=/opt/orange-pi-kvm/src /opt/orange-pi-kvm/.venv/bin/python -m opikvm.state_cli bootstrap
```

Введите токен в HTTPS-форму браузера вместе с новыми данными панели и hostname. Он действует 10 минут, одноразовый; новая выдача отменяет предыдущий. Не передавайте токен в чат, URL, логи или скриншоты. Активный Wi-Fi сохраняется. Этот консольный шаг нужен для безопасного восстановления уже подключённой, но ещё не настроенной платы; на чистом устройстве обычный путь — setup AP.

## Доступ после настройки

Экран компьютера и **«Настройки» доступны при рабочем сервисе и сетевом соединении браузера с платой**. Способ входа зависит от текущего сетевого режима:

| Режим | Адрес панели |
|---|---|
| Первая настройка или recovery AP | `http://192.168.4.1/` |
| Orange Pi подключена к домашнему Wi‑Fi | `https://LAN_IP_ORANGE_PI/` |
| Внешний доступ через Tailscale | `https://TAILSCALE_IP/` или `https://MAGICDNS_NAME/` |

После первичной настройки используйте новый логин и пароль. Данные `123/123` действуют только в setup-сети до первого успешного сохранения. Чтобы позднее сменить Wi‑Fi, имя устройства, пароль панели или настройки Tailscale, откройте **«Настройки»**. Wi‑Fi, логин и пароль, удалённый доступ раскрываются отдельно; имя устройства, параметры видео, диагностика, обновления и перезапуск находятся в закрытом разделе **«Дополнительно»**. При смене Wi‑Fi текущая сессия может оборваться; затем откройте панель по новому LAN/Tailscale-адресу либо подключитесь к recovery AP, если соединение не восстановилось.

Для повседневной работы на главном экране достаточно **«Подключиться»** и **«Полный экран»**. После подключения основная кнопка меняется на **«Отключиться»**; клавиша **Esc** освобождает ввод. Переход в настройки также прекращает управление — новая сессия сама не запускается. Комбинация Ctrl+Alt+Del доступна в небольшом разделе «Дополнительно» под экраном и отправляется только по явному нажатию. Если изображения нет, сначала проверьте USB-подключение HDMI capture к Orange Pi; встроенный видеодекодер Cedrus не является устройством захвата.

В локальной сети или tailnet откройте:

```text
https://IP_ORANGE_PI/
```

При первом открытии браузер предупредит о локальном self-signed сертификате. HTTP оставлен только для изолированной setup-сети `192.168.4.0/24`; обычный LAN и Tailscale используют HTTPS. Через Tailscale используйте Tailnet IP или MagicDNS hostname. Не включайте Funnel и не пробрасывайте порты 80/443/8000 на роутере.

## Tailscale

После локальной настройки в разделе Tailscale поддерживаются два независимых способа:

- auth key через страницу настроек;
- интерактивная URL авторизации.

Ключ не хранится в state-файле приложения и не выводится API. Установщик не содержит заранее записанных ключей.

Операции Tailscale не требуют повторно вводить пароль Wi-Fi и не переключают радио. Ошибка/ожидание авторизации не блокирует локальное KVM. Ключ передаётся helper через stdin, не помещается в argv. Ссылку авторизации открывайте на устройстве с интернетом, а внешний доступ проверяйте из разрешённого tailnet. Self-signed сертификат остаётся самоподписанным и через Tailscale.

## Сервисы

- `opikvm-gadget.service` — USB HID gadget;
- `opikvm-network.service` — Wi‑Fi client/setup recovery;
- `opikvm-video.service` — единственный ffmpeg capture worker и Unix socket;
- `opikvm.service` — FastAPI/web/HID control;
- `opikvm-tailscale.service` — контроль доступности Tailscale;
- `opikvm-update.service` — проверка и установка совместимого `main`;
- `opikvm-update-recover.service` — восстановление незавершённого обновления до старта runtime;
- `tailscaled.service` — штатный Tailscale daemon;
- `nginx.service` — setup HTTP только для `192.168.4.0/24` и HTTPS для LAN/Tailscale → непривилегированный FastAPI на `127.0.0.1:8000`.

```bash
systemctl status opikvm-gadget opikvm-network opikvm-video opikvm opikvm-tailscale --no-pager
```

## KVM

Веб-интерфейс поддерживает:

- MJPEG HDMI stream;
- Pointer Lock для относительной мыши;
- нажатия/отпускания клавиш и модификаторы;
- Ctrl+Alt+Delete;
- release-all;
- fullscreen;
- разрешение, FPS и MJPEG quality;
- отдельные статусы HID, UDC, capture, Wi‑Fi и Tailscale;
- allowlisted restart сервисов и подтверждаемую перезагрузку.

Первый релиз использует MJPEG. Capture-native MJPEG передаётся без перекодирования. WebRTC является отдельным будущим изменением, если реальные замеры покажут неприемлемую задержку/трафик.

Простой просмотр настроек не занимает управляющий WebSocket. Ввод начинается по кнопке захвата и освобождается при потере фокуса/выходе из управления. Для pointer lock/fullscreen используйте HTTPS; возможности браузера на setup HTTP могут быть ограничены. Quality влияет на перекодирование, но не меняет сжатие уже готового capture-native MJPEG.

## Обновление из GitHub на Orange Pi

Автоматическая проверка запускается при загрузке с сетью и последующих инфраструктурных подключениях. Повторные события объединяются. Неизменившийся SHA не вызывает перезапуска; офлайн-проверка не блокирует LAN. Для ручной проверки:

```bash
sudo /usr/local/sbin/opikvm-update
```

`./scripts/update.sh` вызывает тот же установленный root-owned runner, а не исполняет root-код из пользовательского клона. Код и зависимости подготавливаются в `/opt/opikvm-releases/<sha>`; `/opt/orange-pi-kvm` переключается на проверенный release. Сбой активации вызывает откат, журнал обеспечивает восстановление после прерывания. Сохраняются текущий и предыдущий SHA. Настройки, Wi-Fi, TLS и Tailscale identity находятся вне release.

Рутинное обновление **не запускает полный установщик, apt, reboot, смену Wi-Fi или переподключение HID**. Для изменений платформы вне allowlist (сеть, привилегии, helper, updater) требуется явное обновление установщиком; несовместимая версия отклоняется без частичного применения. См. [контракт updater](docs/updater-integration.md).

**Доверие:** запись в настроенную ветку `main` даёт возможность выполнить код на плате, включая root-код. Подпись коммитов не является обязательной проверкой этой версии. Защитите доступ к репозиторию. Отключить автоматические проверки, сохранив recovery:

```bash
sudo systemctl disable --now opikvm-update.service
sudo chmod -x /etc/NetworkManager/dispatcher.d/90-opikvm-update
```

Чтобы вернуть проверки, восстановите dispatcher через `sudo chmod 0755 /etc/NetworkManager/dispatcher.d/90-opikvm-update`, затем `sudo systemctl enable --now opikvm-update.service`. Не отключайте recovery-service при незавершённом журнале активации.

## Диагностика

```bash
sudo /opt/orange-pi-kvm/scripts/diagnose.sh
```

Ручные проверки:

```bash
nmcli device status
v4l2-ctl --list-devices
/opt/orange-pi-kvm/scripts/find_capture.sh
ls -l /dev/hidg0 /dev/hidg1
cat /sys/class/udc/*/state
tailscale status
```

Ожидается:

- `/dev/hidg0` — клавиатура;
- `/dev/hidg1` — мышь;
- UDC `configured`, когда управляемый компьютер подключён к USB0;
- capture определяется по драйверу `uvcvideo`, а не по фиксированному `/dev/video0`.

UDC `configured` не доказывает получение хостом каждой клавиши/движения — это проверяется на управляемом компьютере.

## Восстановление setup mode

Из локального терминала Orange Pi:

```bash
sudo /opt/orange-pi-kvm/scripts/reset_setup.sh
```

Команда удаляет только проектный `opikvm-client`, сбрасывает onboarding credentials и включает `OrangePi-KVM-Setup`. Она не удаляет Tailscale account и сторонние NetworkManager-профили.

Если недоступны и SSH, и AP, подключите локальную клавиатуру/монитор: остановите watchdog (`sudo systemctl disable --now opikvm-network.service`), отключите setup-профиль (`sudo nmcli connection down opikvm-setup`), включите Wi-Fi (`sudo nmcli radio wifi on`) и выполните `sudo nmtui`. В **Activate a connection** подключитесь к домашней сети, затем `sudo systemctl enable --now ssh` и `hostname -I`. Возвращайте watchdog после установки исправленной версии и проверки сохранения рабочего профиля.

## Безопасность

- Web работает пользователем `opikvm`, не root.
- Root-действия проходят через helper с фиксированными командами и allowlist.
- Panel password хранится как PBKDF2 hash.
- Wi‑Fi secret хранит NetworkManager в root-controlled profile.
- Диагностика не читает secret-файлы.
- Setup credentials публично известны и допустимы только до обязательного onboarding.
- Не публикуйте nginx/KVM напрямую в интернет.
- HID может вводить команды в управляемый компьютер; физически отключайте USB0, когда KVM не используется.

Для распространения передавайте ссылку на Git-репозиторий и инструкцию установки, а не копию `/etc/opikvm`, TLS private key или Tailscale identity. Каждая плата проходит собственную настройку.

## Удаление

```bash
sudo /opt/orange-pi-kvm/scripts/uninstall.sh
```

Удаление сохраняет пакет/аккаунт Tailscale и сторонние сетевые профили; также отключает update-trigger и recovery units проекта.

## Тесты

```bash
python3 -m unittest discover -s tests -v
node --test tests/frontend.test.cjs
node --check web/app.js
for script in scripts/*.sh scripts/opikvm-update scripts/90-opikvm-update; do bash -n "$script"; done
python3 -m compileall -q src tests
openspec validate add-wifi-onboarding-and-safe-remote-access --strict
```

Unit/fixture-тесты не заменяют реальную приёмку AP/DHCP, reboot/recovery, tailnet-доступа, HID-ввода, capture-кадров и задержки видео. Результаты записываются отдельно в OpenSpec; незавершённые аппаратные проверки не помечаются выполненными.
