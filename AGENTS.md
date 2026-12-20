# AGENTS.md — Orange Pi Zero 2W IP-KVM

Каноническая инструкция для агентов. Команды ниже — инструкция, не разрешение
изменять плату. Перед действием прочитайте текущий task, этот файл,
[README](README.md), [OpenSpec config](openspec/config.yaml) и применимый change.
При расхождении старого README с кодом проверяйте actual source/help и явно
сообщайте расхождение; не меняйте платформу для подгонки под документацию.

## 1. Полномочия, baseline и порядок работы

- Любые изменения проекта проходят OpenSpec: discovery → proposal/design/tasks/
  spec → strict validation → доставка exact artifacts владельцу → явное approval
  → apply/проверки → разрешённая доставка → archive только после полной приёмки.
  Approval до доставки artifacts не разрешает apply. Material scope change требует
  пересмотра контракта; не просите повторного approve на неизменённые фазы.
- Для latency scope прочитайте [approval](openspec/changes/add-low-latency-webrtc-video/approval.json),
  [proposal](openspec/changes/add-low-latency-webrtc-video/proposal.md),
  [design](openspec/changes/add-low-latency-webrtc-video/design.md),
  [tasks](openspec/changes/add-low-latency-webrtc-video/tasks.md),
  [spec](openspec/changes/add-low-latency-webrtc-video/specs/low-latency-video/spec.md).
  Literal approval включает этот AGENTS.md; отдельная новая страница настроек
  и обход managed VPN в него не входят. Более узкие ограничения поручения действуют.
- Снимок начала работ 2026-12-14: authoritative source — checkout на Pi,
  `/home/orangepi/orange-pi-kvm`, dirty `main`, HEAD
  `6779f833369e487e8c4f00e2f1bde714122e5795`; active release имел тот же SHA.
  TLS/API/source изменения сверх HEAD ещё не доказывают установленную поставку.
  Mac checkout на `030c05…` был старым и dirty: не reset/clean/stash/rebase поверх
  чужих изменений и не считать его источником истины. Эти значения исторические:
  при каждом продолжении перечитайте HEAD/status/active pointer.
- До редактирования фиксируйте `git status --short`, `git rev-parse HEAD`, список
  своих файлов. Не присваивайте параллельные изменения и не запускайте конкурирующие
  install/stage/test workers без согласования. Нельзя деплоить dirty checkout.
- Не расширяйте read-only GitHub device key на Pi. Публикация идёт только через
  уже разрешённый owner channel (например, отдельный чистый checkout и gh на Mac).
  Новые аккаунты, Gitea, ключи или перенос личных credentials не являются bootstrap.

## 2. Целевая среда и чистый clone с нуля

Native reference: Debian 11 ARM64/aarch64, Python 3.9.2; на проверенной плате
Debian 11.7. README требует Debian/Armbian и Linux 6.1+; install также проверяет
libcomposite/configfs/UDC, Wi-Fi и NetworkManager. Не обновлять ОС, kernel или
системный Python ради новой media library. macOS не заменяет native Linux gates.

Для SSH используйте уже проверенный владельцем профиль, а не адреса из чужой
машины. `TARGET` ниже — SSH alias с настроенными User/IdentityFile/HostKeyAlias
при необходимости; ключи и host keys должны быть подготовлены владельцем.
Не отключайте host key checking и не создавайте новый ключ без разрешения.

```bash
export TARGET='your-verified-ssh-alias'
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=8 "$TARGET" \
  'uname -m; python3 --version; git --version'
```

Следующие действия выполняются **на целевой dev-машине**, не автоматически на
живой плате. Если Git/venv отсутствуют, владелец после разрешения package changes
может поставить минимальные dev prerequisites в собственном интерактивном tty:

```bash
sudo apt-get update
sudo apt-get --no-upgrade install -y git ca-certificates python3 python3-venv curl xz-utils
```

Это не установка appliance: не запускает проектные службы, не настраивает сеть
или HID. Не делать `apt upgrade`, `dist-upgrade`, замену Python или сетевого manager.
Для существующей платы сначала проверьте наличие инструментов — не переустанавливайте
их по привычке. Полный appliance installer имеет отдельные последствия (§5).

В **новом** каталоге (существующий dirty checkout не трогать):

```bash
git clone https://github.com/deorditse/orange-pi-kvm.git
cd orange-pi-kvm
git status --short
git rev-parse HEAD
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python --version
.venv/bin/python -m pip --version
```

[requirements.txt](requirements.txt) закрепляет FastAPI 0.115.6,
uvicorn[standard] 0.34.0 и httpx 0.28.1; transitive lockfile отсутствует, поэтому
сохраняйте фактические версии тестовой среды, не обещайте bit-for-bit dependency
reproduction. Не делать `pip install --upgrade` или добавление aiortc/PyAV молча.
Свежий clone main не содержит непубликованные dirty changes на authoritative Pi:
проверяйте exact candidate и наличие нужных файлов перед тестами.

### Node для frontend fixtures

Frontend — plain JS/CSS/HTML, без npm build/install. Нужен Node с `node:test`;
проверенная native среда — **v22.23.5**, не системный Node из старого Debian.
На reference Pi он уже лежал в
`$HOME/.local/lib/opikvm-dev/node-v22.23.5-linux-arm64/bin`, но не был в PATH:

```bash
export NODE_BIN_DIR="$HOME/.local/lib/opikvm-dev/node-v22.23.5-linux-arm64/bin"
export PATH="$NODE_BIN_DIR:$PATH"
command -v node
node --version
```

Это optional known profile, не обязательный личный путь. На новой машине владелец
предоставляет официальный совместимый ARM64 Node archive и соответствующий
официальный `SHASUMS256.txt`, предварительно проверив происхождение/подпись по
правилам Node. Не угадывайте URL/версию и не используйте curl-pipe-shell для Node.
Например, для локально предоставленных файлов (значения задаёт владелец):

```bash
export NODE_ARCHIVE='/absolute/path/to/node-release-linux-arm64.tar.xz'
export NODE_SHASUMS='/absolute/path/to/SHASUMS256.txt'
(cd "$(dirname "$NODE_ARCHIVE")" && \
  awk -v file="$(basename "$NODE_ARCHIVE")" '$2 == file { print }' "$NODE_SHASUMS" | \
  sha256sum --check --strict -)
# Продолжать только при exit 0 и OK именно нужного archive; checksum не заменяет trust.
mkdir -p "$HOME/.local/lib/opikvm-dev"
tar -xJf "$NODE_ARCHIVE" -C "$HOME/.local/lib/opikvm-dev"
# Установить NODE_BIN_DIR в bin реально извлечённого каталога, затем PATH как выше.
```

Если Node отсутствует, остановите frontend gate с явным blocker, а не выдавайте
пропуск за успех. Не меняйте системный `/usr/bin/node`. `frontend_tls.test.cjs`
также вызывает **root checkout `.venv/bin/python`**, поэтому отдельный системный
Python или только активированная сторонняя venv недостаточны.

## 3. Карта кода, тесты и безопасный dev loop

- [app.py](src/opikvm/app.py) — composition root FastAPI; физические API домены:
  [onboarding](src/opikvm/api/onboarding.py), [control](src/opikvm/api/control.py),
  [common](src/opikvm/api/common.py), [access](src/opikvm/api/access.py).
  [runtime](src/opikvm/api/runtime.py) собирает общие state/auth/session/HID/video/
  network/helper объекты. Не возвращать endpoints в монолит и не обходить gates.
- [config](src/opikvm/config.py), [state](src/opikvm/state.py),
  [sessions](src/opikvm/sessions.py) — configuration и credential generation;
  [video worker](src/opikvm/video_worker.py) — единственный capture producer;
  [helper](scripts/opikvm-helper.sh) — fixed privileged allowlist;
  [updater](src/opikvm/updater.py) независим от app venv.
- Сначала regression test (RED), затем минимальный fix (GREEN), затем refactor и
  independent security/correctness review. Фиксируйте exact source binding/hash,
  Python/Node version, число pass/fail/skip и platform limitations.

В корне **native dev checkout** с подготовленными `.venv` и Node:

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
node --test tests/*.test.cjs
node --check web/app.js
for script in scripts/*.sh scripts/opikvm-update scripts/90-opikvm-update scripts/opikvm-tls; do
  if [ -f "$script" ]; then bash -n "$script"; fi
done
git diff --check
```

Glob запускает все существующие frontend suites; TLS suite находится в
непубликованном source snapshot и может отсутствовать в старом clone. Python
Linux `/proc` credential-drain fixtures на macOS skip: это не native pass.
Unit tests используют disposable fixtures, но не являются реальными systemd
namespace, AP/DHCP, TLS browser, UVC, HID или latency acceptance. Проверяйте tests
перед запуском; новые интеграционные gates могут иметь отдельные требования.
Исторические 327 Python / 131 frontend tests относятся к прежнему source baseline,
не к новой WebRTC реализации и не к поставке. CI workflow в проверенном inventory
не было; если появится — проверять run по exact SHA, а не придумывать зелёный CI.

Если доступен установленный OpenSpec CLI, для текущего approved change:

```bash
openspec list --json
openspec instructions apply --change add-low-latency-webrtc-video --json
openspec validate add-low-latency-webrtc-video --strict
```

Не инициализируйте OpenSpec повторно и не устанавливайте CLI/меняйте schema без
разрешения. Используйте project-local `.agents/skills/openspec-*` workflow.
Отсутствие CLI — явный validation blocker, не повод считать markdown validated.

Не запускайте `python -m opikvm` как безвредный help: [entrypoint](src/opikvm/__main__.py)
запускает сервер; default Settings host — `0.0.0.0`. Production installer задаёт
loopback. Для dev HTTP нужны отдельно изолированные state/devices/helper и явный
loopback bind; не импортируйте live env/credentials и не подключайте dev runtime
к действующему HID или capture. Fixtures предпочтительнее второго web runtime.

## 4. Hardware и сохранение management path

HDMI OUT управляемого ПК → UVC capture → **USB Host expansion board** Orange Pi.
USB0 → управляемый ПК, **Device/HID**, не Host. Mini-HDMI самой Pi — выход.
Не менять USB роли/descriptors/boot overlays ради capture. Cedrus `/dev/video0`
не является HDMI capture; индекс узла определять фактически.

Историческая текущая аппаратура при начале latency работ: USB `345f:2109`,
`/dev/video1`, ffmpeg capture-native MJPEG 1280×720/30. Это не portable default
и не доказывает текущие HDMI frames/HID acceptance. Не запускать второй ffmpeg
на занятом устройстве. [Capture troubleshooting](docs/capture-troubleshooting.md)
содержит более старую диагностику отсутствия capture, а не актуальный статус платы.

Без root и без перезапуска можно читать:

```bash
./scripts/find_capture.sh
v4l2-ctl --list-devices
for unit in opikvm-gadget opikvm-network opikvm-video opikvm opikvm-tailscale nginx; do
  systemctl show "$unit.service" -p ActiveState -p SubState -p NRestarts
done
readlink -f /opt/orange-pi-kvm
```

[diagnose.sh](scripts/diagnose.sh) исключает raw logs/argv, но содержит адреса и
сетевые identifiers: перед передачей результата редактируйте личные данные.
Не читать/дампить `/etc/opikvm/runtime.env`, `/etc/opikvm.env`, state с password
hashes, NM secrets, TLS private keys, Tailscale identity, shell history или env.
Не перезапускать Wi-Fi/SSH/Tailscale/HID и не проверять recovery через единственный
management path. AP и client на одной Wi-Fi радиокарте не работают одновременно.

## 5. Установка, immutable stage и recovery — только с разрешением

Читайте actual [install.sh](scripts/install.sh),
[install_runtime.py](scripts/install_runtime.py), [update.sh](scripts/update.sh),
[update policy](scripts/update-policy.json), [updater contract](docs/updater-integration.md).
Проверка CLI без root и без установки:

```bash
python3 -I scripts/install_runtime.py --help
python3 -I scripts/install_runtime.py activate --help
python3 -I src/opikvm/updater.py --help
# Только на чистом committed checkout; dirty source должен быть отвергнут:
python3 -I scripts/install_runtime.py revision "$PWD"
```

`install.sh` не имеет parser/флага `--help`: он выполняет installation, даже если
передать такой аргумент под sudo. Не пробуйте им проверять синтаксис/возможности.

| Путь | Назначение и последствия |
| --- | --- |
| `sudo ./scripts/install.sh` | Полный bootstrap/platform install: apt update + --no-upgrade install Python/venv, ffmpeg, v4l-utils, NetworkManager, nginx, curl/CA, sudo, openssl, git, SSH, avahi; установка Tailscale при отсутствии; configfs/UDC checks, account/groups, TLS, units, stage + activate. Не dry-run. |
| `sudo python3 -I scripts/install_runtime.py stage "$PWD"` | Из clean tracked HEAD делает SHA archive и venv сразу в final `/opt/opikvm-releases/<sha>`; ставит Python requirements, не OS packages. Не заменяет full bootstrap. |
| `sudo python3 -I scripts/install_runtime.py activate "/opt/opikvm-releases/$SHA"` | Явная platform activation подготовленного exact release с journal/health/rollback; требует prerequisites. `$SHA` — заранее проверенный полный 40-hex commit. Не копировать из dirty source. |
| `./scripts/update.sh` | Без аргументов вызывает sudo installed root-owned `/usr/local/sbin/opikvm-update`; routine compatible main update, не полный installer. |

На существующей плате предпочтителен согласованный explicit stage/activation
план, а не повторный full installer по привычке. `stage` отвергает уже существующий
SHA directory: нельзя удалять/перезаписывать его, он может быть active/last-good.
Не переносить готовую venv: embedded paths требуют final SHA location.
`TAILSCALE_DEB` в install.sh — optional заранее подготовленный читаемый пакет;
это не auth key и не общий dry-run/skip-packages флаг. Без него установщик при
отсутствии Tailscale исполняет официальный installation script из сети.

`--approved-tls-domain` существует **только у `activate`**, требует явно
одобренный exact own FQDN/public issuance scope. `install.sh` не передаёт этот
аргумент. Не подставлять личный domain и не считать trusted HTTPS готовым по
одному наличию TLS source/API. `discovery` — root mutation для local discovery,
не безопасный status/help.

Root выполняется только владельцем в настоящем OS Terminal с проверенным SSH
TTY (`test -t 0` в intended session). Сначала доказать сам SSH/tty, затем owner
вводит sudo password непосредственно там. Tool approval не равно sudo. Не брать
пароль/2FA в chat, файлы, argv/env, не печатать history и не слать команды в
неизвестный password prompt. Denied/expired approval — stop, без обхода другим
tool. Команда и sudo authorization должны относиться к тому же SSH tty.

Installer сохраняет credentials/LAN/SSH/TLS/Tailscale identity вне release;
root-owned staged files переключаются через `/opt/orange-pi-kvm` symlink.
Routine updater не делает apt/reboot/network/HID reset; platform changes вне его
allowlist требуют explicit installer upgrade. Подробный journal contract — в docs.
При незавершённых transactions **не повторять activation** и не удалять journals:

- Installer recovery из проверенного checkout, после owner authorization:
  `sudo python3 -I scripts/install_runtime.py recover`.
- Updater recovery через установленный stable runner:
  `sudo /usr/local/sbin/opikvm-update --recover`.

Это настоящие state-changing recovery, не диагностические команды. Сначала
различить installer journal и updater journal и сохранить прежний release;
не читать секретные transaction backups в чат. Recovery должен работать offline.
Не отключать recovery service и не делать ручной symlink rollback без журнала:
он может вернуть старые platform resources/credential policy неконсистентно.
Не использовать `reset_setup.sh` или uninstall для исправления обычной ошибки.

## 6. Auth, enrollment и сетевые границы

Factory first login/пароли setup описаны в README и допустимы только для ещё не
настроенной платы в разрешённой trusted setup/LAN среде. На существующей плате
использовать сохранённый login и новый owner password, не сбрасывать credentials.
Смена пароля — только owner в UI; пароль Wi-Fi и Tailscale account вводит владелец
в соответствующем UI/официальной enrollment странице. Не собирать auth keys и
не запускать bootstrap-token recovery ради автоматизации теста.

Сохранить server auth, restricted-session, setup latch, Origin/CSRF, credential
и session-generation checks для HTTP, stream, WSS и будущего media signalling.
Клиентский ready flag не authority. Проверка самой Pi в Tailscale не доказывает
доступ браузера с другого устройства; certificate readiness не даёт HID claim.

nginx на плате — локальный HTTPS/auth proxy, не внешний relay. Backend 8000
остаётся loopback; HTTP setup разрешён только предусмотренной setup-сети.
Никаких публичных forwarding/Funnel/VPS/TURN/STUN. Не менять managed GlobalProtect,
client routes, LAN профили или SSH ради latency. Наблюдавшийся Tailscale direct
UDP overlay **не исключает GlobalProtect underlay** и не доказывает полный
client-to-device no-VPN путь.

Latency implementation **pending**, пока не пройдены все actual source, native,
browser, security, installer/rollback и weak-network gates. Approved target:
480p15 / 500 kbit/s старт, скорость важнее качества; MediaMTX ARM64 pinned provider,
H.264 без B-frames, один UVC producer, bounded fresh queues; input остаётся
отдельным надёжным WSS. Planned UDP 8189 bind только own tailnet IPv4, private
control/publish loopback — не установленный endpoint по наличию spec. Strict-direct
режим не делает автоматический TURN/TCP/DERP/MJPEG fallback; explicit legacy MJPEG
не называть strict direct. Provider feasibility или synthetic encoder test не
равны real protected browser media/revocation/performance acceptance.

## 7. Exact source → publication → installed proof

1. Сохранить pre-existing dirty changes. Accepted candidate собрать отдельно,
   проверить source manifest/tests/review и clean tracked commit. Не называть
   dirty bytes SHA HEAD. Не делать broad `git add -A` и не включать чужие файлы.
2. Только при разрешении commit/push: публиковать exact accepted SHA через
   authorized channel, прочитать remote `refs/heads/main` через
   `git ls-remote origin refs/heads/main`, сверить с candidate. Не force-push.
   GitHub main является root/device-code trust boundary, не просто хранилищем UI.
3. Source HEAD/remote main, staged directory и installed pointer — отдельные
   доказательства. После approved activation проверить pointer **и существование
   directory**, non-symlink SHA target, каждый service отдельно, health и served
   asset hashes именно exact release. Успех install exit code сам по себе недостаточен.
4. `/healthz` на loopback должен возвращать status ok независимо от capture/
   Tailscale; он не доказывает авторизованное видео, browser origin/certificate,
   внешний доступ или input. Проверить эти пути отдельно с intended client.
   Не использовать `curl -k` как доказательство trusted TLS; HTTP failures не
   превращать в checksum пустого потока (проверять status/exit, pipefail).
5. Зафиксировать actual attempt/expected SHA/observed active SHA/health и rollback
   evidence без secrets. Закрывать tasks только по named acceptance criteria;
   source suites и их totals не заменяют delivery и аппаратные проверки.
6. Для latency нужны literal impairment matrix, frame-age измерения, real idle/
   active revocation, actual HDMI/browser/HID и отдельные GlobalProtect caveats
   из approved design. Не менять maintenance интерфейс ради `tc` теста.
   Archive только когда все named criteria доказаны; иначе сохранить working
   legacy runtime и открытый change, назвать blockers прямо.
