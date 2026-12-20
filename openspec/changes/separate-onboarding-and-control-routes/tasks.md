# Tasks

## 1. Baseline и RED до переноса

- [x] 1.1 Зафиксировать clean authoritative Pi HEAD, immutable active release и полный HTTP/WebSocket inventory: проверить source/installed SHA, aliases, методы и policy owner каждого маршрута; сохранить evidence без credentials и authorization URL.
- [x] 1.2 Добавить architecture unittest по design.md: подтвердить native RED на текущем монолите именно из-за отсутствия физического разделения, а не import/syntax/fixture failure.
- [x] 1.3 Зафиксировать роли и denial matrix: unauthenticated, restricted factory, ordinary unverified, ordinary verified cookie и допустимый non-browser Basic; проверить существующие ожидаемые statuses/side-effect spies перед адаптацией test seams.

## 2. Физическое разделение

- [x] 2.1 Создать `api.runtime` с единственными services/sessions/latch/input lock и `api.access` с существующей общей policy: проверить native imports на Python 3.9, singleton identity, generation rotation/restart tests и отсутствие обратных imports.
- [x] 2.2 Перенести auth/bootstrap/Wi-Fi/Tailscale/verify handlers и их request models в `api.onboarding`: проверить exact method/path/alias inventory, factory password/CSRF/Origin/console capability tests без изменения assertions.
- [x] 2.3 Перенести рабочие settings/admin/stream/WS и legacy `/api/setup/complete` в `api.control`: проверить deny до verification для каждого operational URL и отсутствие helper/video/HID calls; после verification проверить существующие success/validation/revocation paths.
- [x] 2.4 Вынести assets/health/legacy status в `api.common`, оставить `app.py` composition root: проверить все assets, health peer policy, reduced status до verification и отсутствие HID/video diagnostic reads в этом состоянии.
- [x] 2.5 Обновить только test seams для новых владельцев состояния/функций: проверить сохранение cookie-over-Basic, factory restrictions, CSRF/Origin, error secrecy, concurrent rotation, stream/WS lifetime и release assertions; запрещены module aliasing и fake facade globals.

## 3. Проверка результата

- [ ] 3.1 Довести architecture checker до GREEN на реальном assembled приложении и включить в обычный unittest discovery: проверить полный inventory, однозначное владение, правильное направление imports и отсутствие mutable shadow copies.
- [ ] 3.2 Упражнить checker на missing/extra/duplicate/misowned routes, operational setup-looking alias и forbidden imports, включая comment-shadowing: каждая negative fixture должна отказать по своей причине; очистку гарантировать `finally`, после неё повторить GREEN.
- [ ] 3.3 На Orange Pi выполнить все Python tests и frontend suite, syntax/diff checks, включая импорт API-моделей на реальном Python 3.9: сохранить реальные counts/exit codes и manifest точных source hashes; пропуски не считать проверенным поведением.
- [ ] 3.4 Получить независимое read-only review с проверкой реальных router owners, shared state, всех auth/verification/generation/stream/WS границ и неизменности API; исправить замечания в рамках этого контракта, повторить затронутые tests и manifest binding.
- [ ] 3.5 Закрыть доказанные checker bypasses в рамках существующего контракта: qualified/aliased imports и их direction, BaseModel aliases, runtime-reference copies через контейнеры/boolean/getattr и inline/aliased route registrations; permanent native RED→GREEN для класса эквивалентных форм с гарантированной очисткой, затем повторные clean checker/full-suite/review.

## 4. Доставка и отдельная приёмка refactor

- [ ] 4.1 Commit на Pi и publish точного SHA разрешённым transport без перезаписи dirty workstation checkout: readback remote ref и Pi origin должны совпасть; CI искать по head_sha, отсутствие workflow записать явно, а не считать GREEN.
- [ ] 4.2 Установить этот immutable SHA существующим staged installer: проверить installer result/exit code, installed pointer, наличие release и active services; sudo только в реальном SSH TTY, accounts/Wi-Fi/Tailscale не сбрасывать.
- [ ] 4.3 Проверить установленный backend: loopback health, точные served asset hashes/TLS fingerprint, доступность setup страницы и read-only LAN client smoke с отдельным результатом; не выполнять blind radio handoff, live Tailscale login или физический HID/capture probe.
- [ ] 4.4 Сохранить evidence, повторить strict OpenSpec validation и выполнить archive ТОЛЬКО этого refactor change после его native/review/deployment критериев: проверить исчезновение из active list и наличие archive. Старый onboarding change и незакрытая real-world приёмка остаются открытыми.
