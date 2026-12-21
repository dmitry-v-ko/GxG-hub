# Общая доска для ролей Mastra: готовые решения

> **Статус:** исследование, 9 декабря 2026. Только документы, код не менялся и не запускался.
> **Вопрос:** есть ли готовая общая доска для нескольких агентов-ролей Mastra, чтобы не строить её с нуля.
> **Основа:** оценка архитектора в [PR 45](https://github.com/dmitry-v-ko/GxG-hub/pull/45) (`docs/research/mastra-fit-assessment.md`): в Mastra и Agents v2 подходящей доски нет, в Agents v2 есть только демо-шаблон канбана. Роли и доска описаны в [PR 44](https://github.com/dmitry-v-ko/GxG-hub/pull/44).

## Решение владельца

**Доска живёт в той же базе Supabase, что Agents v2, в отдельной схеме Postgres.** Это закрывает первый открытый вопрос PR 45. Решение передано архитектору комментарием в PR 45.

## Коротко

1. **Готовой доски под наши требования нет.** Ни у Mastra, ни в сообществе нет продукта с нашими типами записей, связями «результат → связка → гипотеза → сигналы» и происхождением. Это подтверждает вывод PR 45.
2. **В Mastra есть доска, но для разработки кода.** Mastra Factory (`@mastra/factory`, Apache-2.0, версия 0.33) даёт доски, фазы, правила, согласования и Postgres. Её карточки — задачи и pull request'ы, агенты — кодовые сессии в песочнице. Для маркетинговых записей не подходит. Архитектор её не упоминал.
3. **Ближе всех — Paperclip** (MIT). Он закрывает захват работы, пробуждения, бюджеты с остановкой, согласования, журнал и интерфейс. Наших типов записей и связей в нём нет. Главное противоречие с решением владельца: его ядро — сотни таблиц в схеме по умолчанию, а не в отдельной схеме.
4. **Рекомендация:** своя тонкая доска в отдельной схеме, собранная из готовых частей Supabase и проверенных приёмов из открытых MCP-досок. Paperclip — второй вариант, только после проверки отдельной схемы или отдельной базы.

## Требования

| № | Требование |
|---|---|
| Т1 | Типизированные записи: сигнал, гипотеза, оффер, связка (креатив + лендинг), эксперимент, результат, задача |
| Т2 | Статусы и жизненный цикл |
| Т3 | Захват работы ролью |
| Т4 | Связи результат → связка → гипотеза → сигналы |
| Т5 | Происхождение: кто, какой моделью, из каких источников |
| Т6 | События, которые будят роли |
| Т7 | История без перезаписи |
| Т8 | Права, бюджеты, согласования |
| Т9 | Человекочитаемый интерфейс |
| Т10 | Работает на нашем Supabase, отдельная схема в базе Agents v2 |
| Т11 | Открытый код, независимость от вендора |

Обозначения: **да** — есть из коробки; **част.** — есть частично или через расширение; **нет** — нет.

## Кандидаты

Звёзды, лицензии и дата последнего коммита — GitHub API на 9 декабря 2026.

### Доски, созданные для агентов

| Кандидат | Лицензия | Зрелость и активность | Т1 | Т2 | Т3 | Т4 | Т5 | Т6 | Т7 | Т8 | Т9 | Т10 | Т11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [Paperclip](https://github.com/paperclipai/paperclip) | MIT | 120 тыс. звёзд, с марта 2026, релиз раз в 1–2 недели (v2026.1207.0) | част.: свои типы — через плагины (`plugin_entities`: тип, статус, JSON) и схемы JSON компании | да: статусы задач, проверки и согласования | да: атомарный захват с блокировкой исполнения | част.: родитель, цели, проекты; связь между задачами только «блокирует» | част.: агент, запуск, расход по модели; источников нет | да: очередь пробуждений в БД, cron, webhook, API | да: журнал действий, ревизии документов и настроек | да: роли, бюджеты с жёсткой остановкой, согласования | да: веб-интерфейс | **нет**: Supabase поддержан, но таблицы ядра в схеме по умолчанию; плагины получают свою схему | да, но телеметрия включена по умолчанию |
| [Mastra Factory](https://github.com/mastra-ai/mastra/tree/main/mastracode/factory) | Apache-2.0 | 0.33, внутри репозитория Mastra, активна | нет: карточка — задача или PR | да: фазы «покой», «работа», «итог», переходы | да: фаза запускает сессию агента | нет | част.: сессии и трассы | да: правила на события, запуск фазы | част.: журнал решений правил | част.: согласование плана и запуска; бюджетов нет | да | част.: Postgres свой, отдельная схема не проверена | да, но по умолчанию — сервисы платформы Mastra |
| [agent-taskboard](https://github.com/khady-source/agent-taskboard) | MIT | 0 звёзд, ноябрь 2026, учебный уровень | нет | да | да: условный `UPDATE`, тест на 20 агентов | нет | част.: имя агента | нет | да: `task_events` в той же транзакции | част.: только владелец закрывает задачу | да | да: обычный Postgres | да |
| [workstream-mcp](https://github.com/ahmad-codex/workstream-mcp) | MIT | 3 звезды, декабрь 2026, .NET 10 | част.: план, задача, находка, вердикт | да: машина состояний задаётся данными | да: захват с TTL и продлением | част. | част. | част.: исходящие очереди в GitHub и Slack | да: журнал только на добавление | част. | да | да: Postgres | да |
| [overclick](https://github.com/ustoppble/overclick) | MIT | 120 звёзд, ноябрь 2026, ранняя стадия | нет | да | да | нет | част. | част. | част. | нет | да | да: Postgres, Drizzle | да |
| [kanban-pro](https://github.com/galvani/kanban-pro) | AGPL-3.0 | 0 звёзд, сентябрь 2026 | нет | да: жёсткие переходы | да: захват с арендой | нет | част. | нет | да: аудит | нет | да | не проверено | да |
| [Writbase](https://github.com/Writbase/writbase) | Apache-2.0 | 12 звёзд, последний коммит март 2026 | нет | да | да | нет | част. | нет | част. | част. | част. | да: Supabase и Edge Functions | да |
| [agent-board](https://github.com/quentintou/agent-board) | MIT | 35 звёзд, последний коммит февраль 2026, для OpenClaw | нет | да | да | част.: зависимости DAG | част. | част.: повторы | да: аудит | нет | да | не проверено | да |
| [Beads](https://github.com/gastownhall/beads) | MIT | 29 тыс. звёзд, активен | нет | да | да | част.: зависимости | част. | нет | да: Dolt хранит версии | нет | нет | **нет**: Dolt, не Postgres | да |
| [kanbo](https://github.com/Krowli/kanbo) | PolyForm Noncommercial | 0 звёзд | — | — | — | — | — | — | — | — | — | — | **нет**: некоммерческая лицензия |

### Обычные трекеры задач

| Кандидат | Лицензия | Зрелость и активность | Т1 | Т2 | Т3 | Т4 | Т5 | Т6 | Т7 | Т8 | Т9 | Т10 | Т11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [Plane](https://github.com/makeplane/plane) | AGPL-3.0 | 64 тыс. звёзд, активен | част.: свои типы задач и поля, по нашим сведениям, в платных редакциях (не перепроверено) | да | част.: назначение без атомарного захвата | част.: связи задач | нет | част.: webhooks | част.: история изменений | част. | да | нет: своя база и сервисы | част.: AGPL |
| [Vikunja](https://github.com/go-vikunja/vikunja) | AGPL-3.0 | 6 тыс. звёзд, активен | нет | част. | нет | част. | нет | част.: webhooks | част. | част. | да | нет: своя база | част.: AGPL |

Общий минус трекеров: они станут вторым источником истины рядом с базой Agents v2. Синхронизация двух баз дороже своих таблиц.

### Готовые части на Postgres и Supabase

Это не доски, а кирпичи для своей доски.

| Часть | Лицензия | Что закрывает |
|---|---|---|
| [pgmq](https://github.com/pgmq/pgmq) (в Supabase — Supabase Queues) | PostgreSQL | Т6: очередь событий в той же базе, доставка с таймаутом видимости |
| Supabase Realtime и Database Webhooks | Apache-2.0 | Т6: изменение строки → вызов HTTP или подписка |
| [pgflow](https://github.com/pgflow-dev/pgflow) | Apache-2.0 | Т6: процессы на Postgres, сделан под Supabase; 300 звёзд |
| [pg-boss](https://github.com/timgit/pg-boss), [graphile-worker](https://github.com/graphile/worker) | MIT | Т6: очереди и cron на Postgres (уже в запасе PR 45) |
| Роли Postgres и RLS в Supabase | — | Т8: права роли на записи доски в самой базе |
| Supabase Studio | Apache-2.0 | Т9: просмотр и правка таблиц для первого прогона |
| [Directus](https://github.com/directus/directus) | MSCL-1.0, не OSI | Т9: админка над существующей схемой; лицензия не открытая |
| [Baserow](https://github.com/baserow/baserow), [Teable](https://github.com/teableio/teable), [NocoDB](https://github.com/nocodb/nocodb) | смешанные: ядро MIT или AGPL, часть платная; у NocoDB своя лицензия | Т9: таблицы для людей; хранят данные в своих схемах, нужна синхронизация |
| [Шаблон биллинга Mastra](https://github.com/mastra-ai/mastra/tree/main/templates/template-agent-workflow-billing) | Apache-2.0 | Т8: готовый приём «резерв до запуска, списание после», в том числе для workflow с паузой |

## Что именно есть в Mastra

- **Списки задач агента** (`TaskSignalProvider`): живут в состоянии одного потока одного агента, одна задача «в работе» за раз. Общей доской не являются ([анонс](https://mastra.ai/blog/introducing-task-lists)).
- **Mastra Factory:** доски с фазами трёх видов, правила на события, исход фазы двигает карточку, согласование плана, журнал решений, MCP-инструменты (`factory_create_work_item`). Карточки привязаны к задачам GitHub, Linear, Jira и к pull request'ам, агенты работают в песочнице с репозиторием. Ценна как образец модели «фаза → навык → исход», не как наша доска.
- **В шаблонах Mastra** (около 50 в `mastra-ai`) общей доски для нескольких ролей нет. В задачах репозитория по словам «board», «kanban», «blackboard» находится только Factory.
- **Поиск по сообществу** (GitHub, блог, статьи) примеров общей доски для ролей Mastra не дал. Discord Mastra не просмотрен: закрыт для поиска.

## Рекомендации

### 1. Своя тонкая доска в схеме `board` базы Agents v2

Совпадает с PR 45 и с решением владельца. Строить почти нечего с нуля: приёмы уже проверены в открытых досках.

- **Записи и статусы (Т1, Т2):** таблица на тип или одна таблица с `type` и JSON-схемой на тип. Переходы статусов — таблица разрешённых переходов и триггер, как машина состояний в workstream-mcp.
- **Захват (Т3):** условный `UPDATE … WHERE status = 'open'` или `FOR UPDATE SKIP LOCKED` плюс `lease_until`, как в agent-taskboard и workstream-mcp.
- **Связи (Т4):** таблица `links`.
- **Происхождение (Т5):** колонки роль, модель, `run_id`, источники.
- **История (Т7):** `board_events` пишется в той же транзакции, `UPDATE` и `DELETE` запрещены триггером.
- **Пробуждения (Т6):** событие из `board_events` → Supabase Queues (pgmq) или Database Webhook → сигнал роли Mastra.
- **Права (Т8):** отдельная роль Postgres на каждую роль агента и RLS; согласования — workflow Mastra с паузой и Hub; бюджеты — приём резерва из шаблона биллинга Mastra.
- **Интерфейс (Т9):** Supabase Studio на первый прогон; позже — простой вид или Paperclip.

### 2. Paperclip как интерфейс и управление — только после проверки

Брать, если подтвердится одно из двух: ядро Paperclip ставится в отдельную схему (через `search_path` в строке подключения) без поломки миграций, или владелец разрешает отдельную базу. Наши типы — плагином Paperclip в его собственной схеме. Роль Mastra подключается через HTTP-адаптер (Paperclip шлёт webhook на пробуждение) и MCP-сервер `@paperclipai/mcp-server`. Минусы: большой продукт со своей моделью «компании», телеметрию нужно выключить, связи между задачами беднее наших.

## Какой клей нужен при рекомендации 1

1. SQL-миграция схемы `board`: таблицы записей, `links`, `board_events`, переходы, триггеры.
2. MCP-сервер доски: `board.list`, `board.claim`, `board.write`, `board.link`; подключение к Postgres под ролью вызывающего агента.
3. Диспетчер пробуждений: из очереди или webhook в сигнал или запуск нужной роли Mastra; идемпотентный.
4. Таблица расхода и резерв бюджета перед запуском, контроль на каждом шаге (детали в PR 45).
5. Схемы записей в Zod, общие для MCP-сервера и навыков ролей.

## Не проверено

- Ставится ли ядро Paperclip в отдельную схему: в документации об этом ничего нет, код миграций не читали.
- Поддерживает ли `PgFactoryStorage` Mastra Factory имя схемы.
- Свои типы задач в Plane: бесплатная ли это функция.
- Discord Mastra: закрыт для поиска, не просмотрен.
- Лицензия emmett (хранилище событий на Postgres): GitHub не показал файл лицензии, в таблицу не вошёл.
- Ничего не запускалось; оценки — по README, документации и схемам таблиц.

## Источники

Все открыты 9 декабря 2026.

**Mastra**
- Factory: [документация в репозитории](https://github.com/mastra-ai/mastra/tree/main/docs/src/factory) (`what-is-factory`, `configure/boards-and-rules`, `using/work-and-approvals`, `configure/storage`), [пакет](https://github.com/mastra-ai/mastra/tree/main/mastracode/factory), [шаблон](https://github.com/mastra-ai/template-factory), [задачи по доскам Factory](https://github.com/mastra-ai/mastra/issues?q=Factory+board)
- [Списки задач агентов](https://mastra.ai/blog/introducing-task-lists), [task tools](https://mastra.ai/reference/tools/task-tools.md)
- [Шаблон биллинга агентов и workflow](https://github.com/mastra-ai/mastra/tree/main/templates/template-agent-workflow-billing)
- Список шаблонов организации `mastra-ai` (GitHub API)

**Paperclip**
- [Репозиторий и README](https://github.com/paperclipai/paperclip), [база данных и Supabase](https://github.com/paperclipai/paperclip/blob/master/docs/deploy/database.md), [HTTP-адаптер](https://github.com/paperclipai/paperclip/blob/master/docs/adapters/http.md), [MCP-сервер](https://github.com/paperclipai/paperclip/tree/master/packages/mcp-server), схемы таблиц `packages/db/src/schema` (`plugin_database.ts`, `plugin_entities.ts`, `company_schemas.ts`, `issue_relations.ts`)

**Доски для агентов**
- [agent-taskboard](https://github.com/khady-source/agent-taskboard), [workstream-mcp](https://github.com/ahmad-codex/workstream-mcp), [overclick](https://github.com/ustoppble/overclick), [kanban-pro](https://github.com/galvani/kanban-pro), [Writbase](https://github.com/Writbase/writbase), [agent-board](https://github.com/quentintou/agent-board), [Beads](https://github.com/gastownhall/beads), [kanbo](https://github.com/Krowli/kanbo), [Cline Kanban](https://github.com/cline/kanban)

**Трекеры и части на Postgres**
- [Plane](https://github.com/makeplane/plane), [Vikunja](https://github.com/go-vikunja/vikunja)
- [pgmq](https://github.com/pgmq/pgmq), [pgflow](https://github.com/pgflow-dev/pgflow), [pg-boss](https://github.com/timgit/pg-boss), [graphile-worker](https://github.com/graphile/worker), [Supabase](https://github.com/supabase/supabase)
- [Directus](https://github.com/directus/directus), [Baserow](https://github.com/baserow/baserow), [Teable](https://github.com/teableio/teable), [NocoDB](https://github.com/nocodb/nocodb)
