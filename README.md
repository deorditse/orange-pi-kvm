# Orange Pi Zero 2W IP‑KVM

IP‑KVM для Orange Pi Zero 2W (H618), Debian/Armbian и Linux 6.1+.

- HDMI OUT управляемого компьютера принимается USB UVC capture-модулем.
- USB0 Orange Pi работает как стандартная HID-клавиатура и относительная мышь.
- Управление выполняется через браузер.
- При отсутствии Wi‑Fi плата автоматически включает setup-точку.
- Удалённый доступ выполняется через Tailscale, без VPS и проброса портов.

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

## Требования

- Orange Pi Zero 2W;
- Debian/Armbian, Linux 6.1+;
- ядро с `configfs`, `libcomposite` и USB Device Controller;
- NetworkManager;
- USB UVC HDMI capture;
- Python 3, ffmpeg, v4l-utils, nginx;
- исходящий интернет для установки и Tailscale.

## Установка

Скопируйте проект на Orange Pi и выполните:

```bash
cd orange-pi-kvm
sudo ./scripts/install.sh
sudo reboot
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

> Установка по SSH не активирует новый Wi‑Fi-профиль сразу. Setup/client переключение начинается после reboot.

## Первичная настройка

### Как пользоваться

1. Подключите USB0 Orange Pi data-кабелем к управляемому компьютеру — это канал клавиатуры и мыши.
2. Подключите HDMI OUT управляемого компьютера к USB HDMI capture, а capture — к USB Host Orange Pi.
3. Подайте питание на Orange Pi и дождитесь полной загрузки ОС и запуска systemd-сервисов.
4. При первом запуске подключитесь с ноутбука или телефона к `OrangePi-KVM-Setup` и откройте `http://192.168.4.1/`.
5. Укажите Wi‑Fi, новые данные панели, hostname и способ входа в Tailscale, затем завершите настройку.
6. После настройки открывайте панель по `https://TAILSCALE_IP/`, `https://MAGICDNS_NAME/` или по HTTPS-адресу Orange Pi в доверенной локальной сети.

Setup AP появляется **после загрузки ОС и запуска `opikvm-network.service`**, а не сразу при подаче питания. До завершения первичной настройки сервис поддерживает setup AP постоянно. После завершения настройки Orange Pi сначала пытается включить проектный Wi‑Fi client-профиль; если соединение и доступ в сеть работают, setup AP не раздаётся. Если подключение не восстановилось, `OrangePi-KVM-Setup` включается как recovery-сеть не позднее настроенного срока, по умолчанию в пределах 60 секунд и всегда не более 90 секунд.

Для первого входа Orange Pi не должна быть заранее подключена к домашнему Wi‑Fi, роутеру или компьютеру по сети: после загрузки она сама создаёт setup AP. Подключение USB0 к управляемому компьютеру нужно только для HID и не требуется для открытия страницы настройки. Адрес `localhost` использовать нельзя — он всегда означает устройство, на котором открыт браузер. Страница Orange Pi в setup-сети доступна по адресу `http://192.168.4.1/`.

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

В панели:

1. отсканируйте Wi‑Fi;
2. выберите SSID и введите пароль;
3. задайте новый логин и пароль панели (минимум 8 символов);
4. задайте hostname;
5. подключите Tailscale: вставьте auth key либо запросите интерактивную ссылку;
6. сохраните настройки.

Для интерактивного входа на одной Wi‑Fi-карте плата кратко переключится с setup AP на выбранный Wi‑Fi, получит URL Tailscale и вернёт `OrangePi-KVM-Setup`. После повторного подключения откройте выданную ссылку на устройстве с интернетом, затем завершите настройку. SSID можно ввести вручную; для скрытой сети включите соответствующий флажок.

Оставить `123/123` нельзя. После успешного onboarding эти данные перестают работать. При ошибке Wi‑Fi helper возвращает setup-профиль.

## Доступ после настройки

Страница KVM и вкладка **«Настройка» доступны всегда**, пока работает `opikvm.service`. Способ входа зависит от текущего сетевого режима:

| Режим | Адрес панели |
|---|---|
| Первая настройка или recovery AP | `http://192.168.4.1/` |
| Orange Pi подключена к домашнему Wi‑Fi | `https://LAN_IP_ORANGE_PI/` |
| Внешний доступ через Tailscale | `https://TAILSCALE_IP/` или `https://MAGICDNS_NAME/` |

После первичной настройки используйте новый логин и пароль. Данные `123/123` действуют только в setup-сети до первого успешного сохранения. Чтобы позднее сменить Wi‑Fi, hostname, пароль панели или настройки Tailscale, откройте панель любым доступным способом, выберите вкладку **«Настройка»** и сохраните новые значения. При смене Wi‑Fi текущая сессия может оборваться; затем откройте панель по новому LAN/Tailscale-адресу либо подключитесь к recovery AP, если соединение не восстановилось.

В локальной сети или tailnet откройте:

```text
https://IP_ORANGE_PI/
```

При первом открытии браузер предупредит о локальном self-signed сертификате. HTTP оставлен только для изолированной setup-сети `192.168.4.0/24`; обычный LAN и Tailscale используют HTTPS. Через Tailscale используйте Tailnet IP или MagicDNS hostname. Не включайте Funnel и не пробрасывайте порты 80/443/8000 на роутере.

## Tailscale

Поддерживаются два способа:

- auth key через setup-панель;
- интерактивная URL авторизации.

Ключ не хранится в state-файле приложения и не выводится API. Установщик не содержит заранее записанных ключей.

## Сервисы

- `opikvm-gadget.service` — USB HID gadget;
- `opikvm-network.service` — Wi‑Fi client/setup recovery;
- `opikvm-video.service` — единственный ffmpeg capture worker и Unix socket;
- `opikvm.service` — FastAPI/web/HID control;
- `opikvm-tailscale.service` — контроль доступности Tailscale;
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

## Обновление из GitHub на Orange Pi

Рабочая копия на Orange Pi должна быть клоном GitHub-репозитория. Для безопасного fast-forward обновления, повторной установки файлов в `/opt` и перезапуска runtime-сервисов выполните:

```bash
cd ~/orange-pi-kvm
./scripts/update.sh
```

Скрипт откажется обновляться при наличии локальных изменений и запросит `sudo` только для установки и перезапуска сервисов. Эквивалентные ручные команды:

```bash
cd ~/orange-pi-kvm
git pull --ff-only origin main
sudo ./scripts/install.sh
sudo systemctl restart opikvm-video opikvm opikvm-tailscale opikvm-network
```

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

## Восстановление setup mode

Из локального терминала Orange Pi:

```bash
sudo /opt/orange-pi-kvm/scripts/reset_setup.sh
```

Команда удаляет только проектный `opikvm-client`, сбрасывает onboarding credentials и включает `OrangePi-KVM-Setup`. Она не удаляет Tailscale account и сторонние NetworkManager-профили.

## Безопасность

- Web работает пользователем `opikvm`, не root.
- Root-действия проходят через helper с фиксированными командами и allowlist.
- Panel password хранится как PBKDF2 hash.
- Wi‑Fi secret хранит NetworkManager в root-controlled profile.
- Диагностика не читает secret-файлы.
- Setup credentials публично известны и допустимы только до обязательного onboarding.
- Не публикуйте nginx/KVM напрямую в интернет.
- HID может вводить команды в управляемый компьютер; физически отключайте USB0, когда KVM не используется.

## Удаление

```bash
sudo /opt/orange-pi-kvm/scripts/uninstall.sh
```

Удаление сохраняет пакет/аккаунт Tailscale и сторонние сетевые профили.

## Тесты

```bash
python3 -m unittest discover -s tests -v
bash -n scripts/*.sh
python3 -m compileall -q src tests
openspec validate add-wifi-onboarding-and-safe-remote-access --strict
```
