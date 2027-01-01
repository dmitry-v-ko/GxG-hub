# Mastra и целевая архитектура: что закрывает, что нет

> **Статус:** исследование, 9 декабря 2026. Ничего не меняет в коде, спецификациях и решениях. Решения владельца — в записи решений ([PR 43](https://github.com/dmitry-v-ko/GxG-hub/pull/43), `docs/decisions/2026-12-09-system-direction-and-mvp1.md`); роли и доска — в исследовании ([PR 44](https://github.com/dmitry-v-ko/GxG-hub/pull/44), `docs/research/agent-roles-shared-board.md`). Оба PR на эту дату не слиты.
> **Вопрос:** для каждого согласованного требования — закрывает ли его Mastra из коробки, с небольшим клеем или нет, и что взять вместо.
> **Обзор архитектуры всей системы** (задача `run_2e2343b197fb`) в репозитории не найден: ни ветки, ни PR, в Orca есть только описание задачи. Вместо него использован [system-architecture/README.md](../../system-architecture/README.md).

## Коротко

1. **Mastra закрывает «роль-агента» почти целиком.** Агент с инструкциями, навыками, памятью в Postgres, инструментами через MCP, cron-расписанием и пробуждением по сигналу — всё это есть в ядре 1.x под Apache-2.0 и уже стоит в GxG Agents v2 (`@mastra/core` 1.71.0).
2. **Mastra не даёт общей доски.** Её задачи (`TaskSignalProvider`) живут внутри одного потока одного агента. Доска — наша таблица в Postgres хранилища контекста, отдаётся ролям как MCP-инструменты. Это ядро предметной области, а не изобретение велосипеда: готового трекера с нашими типами, связями и происхождением нет.
3. **Жёсткие процессы (запуск рекламы, бюджет, публикация, согласование) — workflow Mastra с паузой и возобновлением.** Снимки хранятся в Postgres, пауза переживает перезапуск. Внешние эффекты по-прежнему идут через путь Hub «предложить → согласовать → исполнить».
4. **Главные пробелы, которые закрываем клеем, а не новым движком:** пробуждение роли по изменению доски и права ролей на записи доски. Бюджеты ролей с жёсткой остановкой — больше, чем клей: резерв до запуска и контроль расхода внутри запуска.

## Требования и вердикты

Версии и даты — по npm и документации Mastra на 9 декабря 2026. Последняя стабильная версия — `@mastra/core` 1.87.0 (2 декабря 2026); 1.0 вышла 20 января 2026.

### Роли, процессы, сервисы, принципы

| Требование | Mastra | Что использовать и как |
|---|---|---|
| Постоянная роль (аналитик, наблюдатель сигналов, креативщик): модель + инструкции + навыки | **Из коробки** | `Agent` с `instructions`, навыками (`skills/`, формат SKILL.md) и инструментами. Модель задаётся строкой `провайдер/модель` и меняется без кода ([models](https://mastra.ai/models)). |
| Своя память и состояние роли между запусками | **Из коробки** | `@mastra/memory`: история по `threadId`, рабочая память по `resourceId` (шаблон или схема), семантический поиск, Observational Memory (с февраля 2026). Хранение — Postgres, уже используемый в Agents v2 ([memory](https://mastra.ai/docs/memory/overview)). **Но:** память роли — это её заметки, а не истина. Истина о гипотезах и результатах — на доске. |
| Пробуждение по времени | **Из коробки** | Расписания агентов с 1.50.0 (июль 2026): `mastra.schedules.create({ agentId, cron, prompt, threadId, resourceId })` (`threadId` без `resourceId` отклоняется с ошибкой `SCHEDULES_MISSING_RESOURCE_ID`), хранятся в БД, переживают перезапуск, есть пауза и ручной запуск. С `threadId` запуск приходит в поток роли как сигнал ([schedules](https://mastra.ai/docs/harness/schedules), [анонс](https://mastra.ai/blog/introducing-schedules-for-agents-and-workflows)). Agents v2 уже включает планировщик (`scheduler: { enabled: true }`). Ограничение: доставка «best effort», до трёх попыток, срабатывание можно пропустить. |
| Пробуждение по событию | **Немного клея** | Сигналы (с 1.39.0) будят поток агента; есть webhook-провайдер ([signals](https://mastra.ai/docs/signals/overview)). Помечены **experimental**. Шина событий Mastra по умолчанию живёт в одном процессе. Клей: изменение доски пишет событие в таблицу `board_events`; маленький диспетчер (workflow Mastra по расписанию раз в минуту или по webhook) читает новые события и шлёт сигнал нужной роли. Новых зависимостей не нужно. |
| Жёсткие workflow для контролируемых шагов | **Из коробки** | `createWorkflow`/`createStep`, ветки, параллель, `suspend()`/`resume()`, шаг согласования человеком, снимки в БД, `restart()` после сбоя, история запусков ([suspend/resume](https://mastra.ai/docs/workflows/suspend-and-resume), [snapshots](https://mastra.ai/docs/workflows/snapshots)). Для внешних эффектов шаг workflow вызывает Hub `propose` и ждёт решения Approval Service, а не согласует сам. |
| Узкие сервисы как инструменты через Hub/MCP | **Из коробки** | `MCPClient` из `@mastra/mcp` (stdio, Streamable HTTP, OAuth). Роли видят только инструменты Hub; права и согласования проверяет Hub ([mcp-client](https://mastra.ai/reference/tools/mcp-client)). |
| Hub и контекст компании раздельно | **Не задача фреймворка** | Mastra хранит своё (память, снимки, трассы) в своей БД. Доска и контекст — отдельная схема хранилища контекста, Hub — отдельно. Не класть бизнес-записи в память Mastra. |
| Независимость от вендора, открытый код | **Немного клея** | Ядро Apache-2.0. Каталоги `ee/` — исходники под Mastra Enterprise License v2.0 (с 22 сентября 2026), в продакшене нужен ключ: RBAC, тонкие права, SSO в Studio, Agent Builder ([license](https://mastra.ai/docs/license)). **Правило:** не использовать ничего из `ee/`. Агенты пишутся на TypeScript, данные доски и навыки лежат вне Mastra, поэтому фреймворк заменяем. |
| Рассчитано на умнеющие модели | **Из коробки** | Логика в инструкциях и навыках, модель меняется строкой. Сами авторы сдвигаются к простым схемам: `.network()` устарел, рекомендован «супервизор с подагентами» ([миграция](https://mastra.ai/reference/migrations/network-to-supervisor)). |

### Общая доска

| Требование | Mastra | Что использовать и как |
|---|---|---|
| Типизированные записи: сигнал, гипотеза, оффер, связка, эксперимент, результат, задача | **Нет** | Таблицы Postgres в хранилище контекста. Схемы записей — Zod/JSON Schema, их же используют инструменты ролей. |
| Статусы и жизненный цикл | **Нет** | Колонка `status` и проверка разрешённых переходов в БД (функция или триггер), а не в промпте. |
| Захват работы | **Нет** | `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED) RETURNING` и `lease_until`; просроченный захват возвращается в очередь. |
| Связи результат → связка → гипотеза → сигналы | **Нет** | Таблица `links` (откуда, куда, тип связи). |
| Происхождение (кто, какой моделью, из каких данных) | **Немного клея** | Поля записи: роль, модель, `run_id`, ссылки на источники. Трассы Mastra (`@mastra/observability`, экспорт в OTel/Langfuse) дают «как», запись на доске — «что». |
| События, которые будят роли | **Немного клея** | Триггер пишет `board_events` → диспетчер → сигнал или запуск роли (см. выше). |
| История без перезаписи | **Нет** | `board_events` только на добавление: триггер запрещает `UPDATE` и `DELETE`. Текущие записи — проекция. |
| Права, лимиты, согласования | **Частично** | Согласования: `requireApproval` у инструментов и паузы workflow — **из коробки**; внешние эффекты — Hub. Права ролей на записи доски — проверка в MCP-сервере доски по роли вызывающего (RBAC Mastra в `ee/`, не берём). |
| Бюджеты с жёсткой остановкой | **Нет** | Готовой остановки по деньгам на роль в документации Mastra **не нашли** (код не просмотрен целиком); есть `maxSteps` и условия остановки. Проверка только перед пробуждением **не** жёсткий лимит: при расходе 9,90 из 10 запуск, который стоит больше остатка, всё равно пройдёт. Нужно два механизма. (1) **Резерв до запуска:** атомарно списать в таблице расхода оценку максимальной стоимости запуска (`maxSteps` × предел токенов на шаг × цена); не хватает остатка — роль не будится. (2) **Контроль внутри запуска:** после каждого вызова модели или шага записать фактический расход и остановить запуск, если резерв исчерпан (условие остановки или процессор Mastra на каждом шаге; предел токенов на один вызов ограничивает перерасход одним шагом). В конце запуска неиспользованный резерв возвращается. |
| Человекочитаемо | **Нет** | Studio Mastra — инструмент разработчика (трассы, запуски), не доска. Для MVP-1 — простой вид над таблицами; как вариант — испытать Paperclip как интерфейс (см. ниже). |

## Рекомендуемый стек MVP-1

**Mastra 1.x (роль «аналитик», расписание и сигналы, workflow с паузой) + Postgres (доска и события в схеме хранилища контекста) + MCP-сервер доски + GxG Hub для всех внешних инструментов и согласований.**

- **Одна роль** — аналитик, как рекомендует PR 44. Наблюдатель сигналов и креативщик — позже, когда шаг станет узким местом.
- **Доска:** 4–5 таблиц, `links`, `board_events`, захват через `SKIP LOCKED`. Инструменты доски (`board.list`, `board.claim`, `board.write`, `board.link`) — отдельный MCP-сервер у хранилища контекста, не в Hub.
- **Пробуждение:** cron-расписание Mastra для аналитика плюс диспетчер событий доски как workflow Mastra по расписанию. Отдельный движок очередей не нужен.
- **Жёсткие шаги:** workflow Mastra с `suspend()` для «опубликовать лендинг» и других эффектов, исполнение — через Hub.
- **Не брать в MVP-1:** `ee/`-части Mastra, durable agents (бета), `@mastra/temporal` (experimental), Inngest (лицензия SSPL с переходом на Apache-2.0 через три года).
- **Запасные компоненты, если Mastra не хватит:**
  - пробуждения и очереди — [pg-boss](https://github.com/timgit/pg-boss) (MIT, cron и pub/sub на Postgres);
  - долговечные процессы — [DBOS Transact](https://github.com/dbos-inc/dbos-transact-ts) (MIT, библиотека над тем же Postgres) или [Trigger.dev](https://github.com/triggerdotdev/trigger.dev) (Apache-2.0); [Temporal](https://github.com/temporalio/temporal) (MIT) — только при большом объёме;
  - доска и интерфейс — испытание [Paperclip](https://github.com/paperclipai/paperclip) (MIT): атомарный захват, рутины по cron и webhook, бюджеты, согласования, журнал. Брать, только если его задачи несут наши типы и связи и роль Mastra подключается к нему по HTTP; иначе свои таблицы.

## Риски

1. **Скорость изменений Mastra.** Минорный релиз почти каждую неделю; Agents v2 на 1.71, актуальна 1.87. Сигналы — experimental, durable agents — бета. Снижение: доска и навыки вне Mastra, обновления по одной версии с тестами.
2. **Расширение `ee/`.** Часть функций уже требует ключа (RBAC, SSO в Studio, Agent Builder). Если туда уедут нужные функции, придётся писать клей или менять фреймворк. Снижение: права и бюджеты — у нас в БД и в Hub.
3. **Надёжность пробуждений.** Расписание Mastra — «best effort», работает только при запущенных фоновых воркерах. Снижение: диспетчер событий идемпотентный, по `board_events` видно непрочитанное.
4. **Повторы при сбоях.** После восстановления durable-запуска вызовы инструментов без сохранённого результата выполняются снова. Снижение: эффекты только через Hub с одноразовым токеном; инструменты доски идемпотентные.
5. **Две памяти.** Если гипотезы попадут в рабочую память роли, а не на доску, истина раздвоится. Снижение: правило в навыке роли и проверка в ревью.

## Открытые вопросы владельцу

1. Где физически живёт доска MVP-1: в той же БД Postgres, что Signals и Agents v2 (отдельная схема), или в отдельной базе хранилища контекста?
2. Единица бюджета роли для MVP-1: деньги на модели, число пробуждений или число действий?
3. Нужен ли человекочитаемый интерфейс доски в MVP-1, или хватит таблиц в админке БД на первый ручной прогон?
4. Испытываем ли Paperclip как интерфейс доски после первого прогона (как предлагает PR 44)?
5. Обновляем ли Agents v2 с Mastra 1.71 до 1.87 перед началом работ над ролью?

## Метод и что не проверено

Три независимых поиска: возможности Mastra по документации в репозитории, npm и релизам; идеология и roadmap по блогу, книге и документации; альтернативы по README и лицензиям через GitHub API. Дополнительно прочитан `package.json` и `src/mastra/index.ts` в GxG Agents v2 и типы установленного `@mastra/core` 1.71.0 (расписания агентов, сигналы, durable agents). Код не запускался.

**Не проверено:** бюджеты с жёсткой остановкой в Mastra (не найдены в документации, код не просмотрен целиком) и какой из механизмов Mastra (условие остановки или процессор) удобнее для контроля расхода на каждом шаге; подключение агентов Mastra к Paperclip; ожидание согласования в DBOS; точные адреса страниц mastra.ai (сопоставлены с путями документации в репозитории).

## Источники

Все открыты 9 декабря 2026, если не указано иное.

**Mastra**
- Релизы и версии: [GitHub releases](https://github.com/mastra-ai/mastra/releases), `npm view @mastra/core time` (1.0.0 — 2026-01-20; 1.32.0 — 2026-05-04; 1.50.0 — 2026-07-06; 1.87.0 — 2026-12-02)
- [Анонс Mastra 1.0](https://mastra.ai/blog/announcing-mastra-1) (2026-01-20); [Series A](https://mastra.ai/blog/series-a) (2026-04-09); [Расписания агентов и workflow](https://mastra.ai/blog/introducing-schedules-for-agents-and-workflows) (2026-07-08); [Agent Network](https://mastra.ai/blog/agent-network) (2025-10-10)
- Документация: [memory](https://mastra.ai/docs/memory/overview), [suspend/resume](https://mastra.ai/docs/workflows/suspend-and-resume), [snapshots](https://mastra.ai/docs/workflows/snapshots), [scheduled workflows](https://mastra.ai/docs/workflows/scheduled-workflows), [schedules](https://mastra.ai/docs/harness/schedules), [durable agents](https://mastra.ai/docs/harness/durable-agents), [signals](https://mastra.ai/docs/signals/overview), [pubsub](https://mastra.ai/docs/server/pubsub), [human-in-the-loop](https://mastra.ai/docs/agents/human-in-the-loop), [supervisor agents](https://mastra.ai/docs/agents/supervisor-agents), [network → supervisor](https://mastra.ai/reference/migrations/network-to-supervisor), [workflow runners](https://mastra.ai/docs/deployment/workflow-runners), [MCPClient](https://mastra.ai/reference/tools/mcp-client), [MCPServer](https://mastra.ai/reference/tools/mcp-server), [evals](https://mastra.ai/docs/evals/overview), [license](https://mastra.ai/docs/license)
- Лицензия: [LICENSE.md](https://github.com/mastra-ai/mastra/blob/main/LICENSE.md), [ee/LICENSE](https://github.com/mastra-ai/mastra/blob/main/ee/LICENSE)
- Книга: [Principles of Building AI Agents](https://mastra.ai/books/principles-of-building-ai-agents) (3-е изд., прочитано только оглавление)
- Локально: GxG Agents v2 (`dmitry-v-ko/gxg_agents_v2`), `mastra/package.json`, `mastra/src/mastra/index.ts`, коммит `14871865` от 2026-11-23

**Альтернативы** (лицензии и версии — GitHub API)
- [Paperclip](https://github.com/paperclipai/paperclip) — MIT, v2026.1207.0 (2026-12-08)
- [pg-boss](https://github.com/timgit/pg-boss) — MIT, 12.41.0 (2026-12-04); [graphile-worker](https://github.com/graphile/worker) — MIT, v0.18.1
- [DBOS Transact TS](https://github.com/dbos-inc/dbos-transact-ts) — MIT, v5.7 (2026-11-24)
- [Trigger.dev](https://github.com/triggerdotdev/trigger.dev) — Apache-2.0, v4.9.4 (2026-12-08)
- [Temporal](https://github.com/temporalio/temporal) — MIT, v1.32.3 (2026-12-07)
- [Hatchet](https://github.com/hatchet-dev/hatchet) — MIT, v0.123.4
- [Inngest](https://github.com/inngest/inngest/blob/main/LICENSE.md) — SSPL 1.0 с переходом на Apache-2.0 через три года
- [Restate](https://github.com/restatedev/restate/blob/main/LICENSE) — BSL 1.1
- [LangGraph JS](https://github.com/langchain-ai/langgraphjs) — MIT; пересекается с Mastra, пробелов не закрывает
- [Beads](https://github.com/steveyegge/beads) — MIT, хранит данные в Dolt, ориентирован на кодовых агентов; [Plane](https://github.com/makeplane/plane), [Vikunja](https://github.com/go-vikunja/vikunja) — AGPL-3.0; есть webhooks ([Plane](https://developers.plane.so/dev-tools/intro-webhooks), [Vikunja](https://vikunja.io/docs/webhooks/)), которыми можно будить роли, но нет наших типов записей, связей и происхождения, и пришлось бы синхронизировать два источника истины
