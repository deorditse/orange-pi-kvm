# Proposal

## Why

Первый этап не может пройти реальную браузерную приёмку: существующий nginx выдаёт self-signed сертификат без SAN, обычная проверка TLS завершается curl60. Нужен доверенный удалённый адрес без изменения рабочей локальной сети и без установки собственного CA на клиент.

## What Changes

- Добавить доверенный HTTPS для **точного собственного Tailscale FQDN** платы через сертификат, запрошенный штатным `tailscale cert`, и дополнительный nginx SNI virtual host.
- Сохранить существующий default HTTPS server, его локальную certificate identity и защищённый AP HTTP: публичный сертификат не обещает доверие к LAN IP, tailnet IP, `.local` или сокращённому имени.
- Добавить ограниченный root lifecycle выпуска/продления, проверку пары/имени/срока, атомарное включение, nginx validation, readback и rollback. Не заменять nginx на Serve и не включать Funnel.
- Использовать этот собственный FQDN как основной копируемый удалённый адрес только после подтверждённой активации сертификата; не открывать ввод автоматически и не переносить сессии между origins.
- Сохранить обязательную server verification и существующие auth/CSRF/generation/input fences. Ошибки удалённого TLS не выключают рабочую LAN.
- Выпуск означает согласие владельца на внешнюю публикацию **имени узла и tailnet DNS suffix в Certificate Transparency**. Это раскрытие имени, не открытие панели в Интернет. Выпуск до согласования запрещён.

## Capabilities

### New Capabilities

- `trusted-management-https`: собственный доверенный FQDN, ограниченный lifecycle сертификата, безопасная интеграция nginx и честная приёмка.

### Modified Capabilities

Нет canonical capabilities: `openspec list --specs --json` вернул пустой список. Дополнение согласуется с активными `add-wifi-onboarding-and-safe-remote-access` и `separate-onboarding-and-control-routes`, не отменяет их guards и оставшиеся live gates.

## Impact

- Существующие поверхности: `systemd/opikvm-nginx.conf`, `scripts/install_runtime.py`, `src/opikvm/tailscale.py`, `web/app.js`; необходимые API/runtime/configuration поверхности уточнить чтением перед apply.
- Предлагаемые новые поверхности: ограниченный TLS lifecycle runner, service/timer, secret-free readiness metadata и соответствующие native/frontend/installer fixtures. Это проект новых файлов, не утверждение об их наличии.
- Не меняются аккаунты, Wi-Fi, SSH, Tailscale identity, ОС и private keys локального default TLS. Нет общего sudo API, web-triggered shell или доверия к произвольному hostname.
- Доставка — только точный immutable release через существующий staged installer. Нельзя запускать dirty checkout вместо release.
- По последнему указанию пользователя Gitea и Git-записи отложены. До commit/push необходимо отдельно выяснить, относилось ли «без гита» только к трекеру. Можно одобрить разработку без публикации, но тогда установка нового release остаётся отложенной.
- Этот набор — ещё не apply authorization: сертификаты, nginx и trust store не изменены.
