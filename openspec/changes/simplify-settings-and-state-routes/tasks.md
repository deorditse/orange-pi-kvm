# Tasks

Статус: proposal-only, apply ещё не разрешён. Нужен единый approve после доставки всех четырёх `.md` artifacts. Старые passing totals не являются доказательством этих UI routes.

## 1. Reviewed contract and baseline

- [ ] 1.1 Строго проверить и доставить proposal/design/tasks/settings-navigation spec; после единого approve записать literal approval, hashes и allowed/excluded actions, сверить копии на авторитетной Pi. Проверка: strict validation и hash readback exact review set.
- [ ] 1.2 Зафиксировать dirty baseline, installed pointer и источник существующих controls/security fences; сверить права/состояние partial nginx fixture. Проверка: source manifest и инвентарь UI/API/WS без чтения секретов.
- [ ] 1.3 Уточнить в предыдущем active device-management delta единую settings entry point вместо одной длинной страницы, сохранив прежние scenario headings и обязательные функции; ничего не архивировать преждевременно. Проверка: strict validation всех затронутых changes и review diff.

## 2. UI routing and protected shell

- [ ] 2.1 Написать RED native tests для каждого перечисленного UI path и session classes anonymous/replacement-required/unverified/verified; отрицательные unknown API/WS/assets, methods и encoded paths. GREEN: только явный shell allowlist, прежние auth/setup/CSRF/generation/input denials не ослаблены.
- [ ] 2.2 Добавить маленький pathname/history router и разрешение server-authoritative состояния. Проверка: прямые ссылки, refresh, entry `/`, login/password/setup gates, абсолютные asset/API/WS URLs, Back/Forward и modifier-click.
- [ ] 2.3 Добавить navigation ownership к прежнему auth epoch, single-flight status и безопасной очистке secret fields. Проверка: deferred scan/POST/clipboard, logout/rotation, history без tokens, polling не навигирует и не стирает nonsensitive drafts.
- [ ] 2.4 Сохранить release-all/CAD/socket/pointer-lock поведение при уходе с KVM, снять screen consumer вне KVM и не подключаться на возврате. Проверка: explicit connect-only и zero-claim на direct links/refresh/popstate, отдельные lifecycle regressions.

## 3. Simple page composition

- [ ] 3.1 Сделать `/settings` коротким списком четырёх разделов, общую компактную network шапку и понятные back links. Проверка: нет expanded forms, ID/SHA/technical grid на menu; нет дублирующихся ID/active forms; длинные имена инертны.
- [ ] 3.2 Разделить `/network` current state и явный flow замены сети; warning и recovery details появляются по действию, unknown не становится success. Проверка: synthetic success/failure/unknown, повторный вход и сохранение последнего авторитетного результата без radio writes в fixtures.
- [ ] 3.3 Упростить `/remote`: connected не предлагает повторную регистрацию основным действием, Tailscale/HTTPS состояния раздельны, инструкция закрыта; доверенная own link/copy только по прежнему строгому контракту. Проверка: login-required/pending/failed/Running плюс TLS pending/error/expired/foreign/ready, stale action outcomes и отсутствие auto-enrollment/navigation.
- [ ] 3.4 Перенести credentials в `/account`, имя и закрытые дополнительные настройки в `/device`, сохранив все прежние возможности/подтверждения и screen-only input controls. Проверка: field bindings, неподтверждённые операции без helpers, backend allowlist/auth regressions и доступность retained actions.

## 4. Exact source and browser acceptance

- [ ] 4.1 На Pi прогнать affected и full native/frontend suites, shell/diff/static checks, strict OpenSpec для всех затронутых changes. Проверка: discovered/executed/skip totals, hash/mode manifest до/после; interrupted nginx test не считать passed без своего выполнения.
- [ ] 4.2 Проверить каждый объявленный UI route в настоящем браузере на ширинах320/360/430/639/640/641/1280 с подходящими synthetic sessions/states. Проверка: выбранный URL/view, без горизонтального overflow/console errors/unexpected sockets, клавиатура и минимум44px targets; сохранить точную матрицу и screenshots.
- [ ] 4.3 В реальном браузере отдельно завершить scheduled poll на settings subpage; проверить internal navigation, refresh, Back/Forward, deep-link signed-out/restricted/unverified, поздние scan/POST/clipboard responses. Проверка: route не сброшен, history не растёт от polling, mutations не повторяются, input остаётся disconnected после возврата; synthetic evidence явно подписана, temporary listeners остановлены.
- [ ] 4.4 Прогнать реальные disposable nginx deep-link/shell/proxy tests без production ключей и listener-ов; получить independent security/correctness review navigation/allowlist/async/input lifecycle и точных hashes. Проверка: native output, чистый cleanup; все blockers исправлены RED/GREEN и повторно приняты.

## 5. Approved immutable delivery

- [ ] 5.1 Опубликовать только exact accepted revision через существующий авторизованный путь, не меняя restricted device key и грязный Mac checkout; Gitea не использовать. Проверка: local/source SHA, remote ref readback и CI exact-SHA если pipeline существует.
- [ ] 5.2 Staged immutable installer в проверенном настоящем SSH TTY; не заменять release mutable checkout. Проверка: attempt record, exact pointer/directory/services/health/served assets и сохранённый LAN/SSH, без чтения credentials; sudo вводит владелец только в настоящем Terminal.
- [ ] 5.3 На установленной версии проверить прямую загрузку и refresh всех UI paths, state gates, Back/Forward и settings poll, без повторного network/enrollment mutation и без захвата HID. Проверка: browser/HTTP evidence exact release; fixture versus production различаются. Ordinary trusted tailnet HTTPS проверять в прежнем TLS scope, не маскировать конфликт клиентского маршрута.
- [ ] 5.4 Обновить execution evidence и архивировать только после всех доказанных критериев этого change. Проверка: strict validation, активный change исчез, archive существует и canonical settings-navigation spec содержит принятые требования; прежние radio/TLS/external/hardware gates остаются открытыми до собственной приёмки.
