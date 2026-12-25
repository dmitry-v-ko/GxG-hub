# GxG Hub — спецификации v1

**Статус:** целевое решение от 2026-11-20. Ничего из описанного ниже ещё не реализовано и не развёрнуто, если прямо не сказано обратное. Есть только JSON Schema в `schemas/` и smoke-тесты в `tests/contract/`.

Зачем существует проект и чего мы не строим, описано в [intent.md](../../intent.md). Здесь — как именно.

## Документы

| Документ | Отвечает на вопрос |
| --- | --- |
| [Целевая платформа](target-platform-v1.md) | Из каких компонентов состоит Hub, кто чем владеет, как устроены tenant'ы |
| [Security](security-v1.md) | Кому и почему мы доверяем: identity, границы доверия, сеть, секреты, kill switch |
| [Эффекты и согласование](effects-and-approval-v1.md) | Как агент предлагает действие, человек его одобряет, а Executor исполняет ровно один раз |
| [Политика согласования](approval-policy-v1.md) | Когда нужен человек, когда авто-одобрение, когда запрет; квоты на `propose` |
| [Approval Service](approval-service-v1.md) | Как это построить: модель данных, переходы, API, UI, бот, webhooks, хранение, эксплуатация |
| [Права на ресурсы](resource-grants-v1.md) | Кто может читать этот чат или документ: RID, grants в Git, bundle, `GrantResolver` |
| [MCP Connector Contract](mcp-connector-contract-v1.md) | Обязательные требования к любому коннектору: имена, схемы, ошибки, результаты, эффекты |
| [MCP Toolkit](mcp-toolkit-v1.md) | Как быстро и единообразно сделать новый коннектор |
| [Reference-коннектор `demo`](demo-connector-v1.md) | Эталонный коннектор и мишень для тестов: tools, fixtures, fake provider |
| [Интеграция сервисов](service-integration-v1.md) | Как подключаются KB, Telegram, Signals, Voice |
| [Сбор контактов для CRM](crm-contact-capture-v1.md) | Предложение, не принято: как контакт попадает в CRM, где хранится согласие, что разрешено агентам |
| [Исполнитель скриптов](script-executor-v1.md) | Контракт исполнителя скриптов (code mode), в вехи пока не входит |
| [Общее файловое хранилище](file-storage-v1.md) (предложение) | Фасад в Hub и только входящие пути в хранилище, общий диск VDS, права, байтовые билеты, резервная копия и перенос файлов |
| [Управление доступами (`hub-admin`)](hub-admin-v1.md) | Как оператор меняет доступы из Claude или Codex без UI: три tools, сужение сразу, расширение с кнопкой в боте |
| [Hub catalog](catalog-v1.md) (proposed) | How a person finds their way among hundreds of servers: connector cards, generated tags, rights table, one catalog page, client view with access requests, bypass list |
| [Conformance Matrix](conformance-matrix-v1.md) | Какие тесты должны пройти, прежде чем что-то включать |
| [Roadmap](roadmap-v1.md) | Этапы, PoC, критерии GO/NO-GO, порядок миграции |
| [Mastra v2 decomposition decision](../decisions/2026-12-10-mastra-v2-decomposition.md) | Owner decisions of 2026-12-10: module targets, hosts, extraction order and cutover gates |
| [Mastra extraction, steps 1–3](mastra-extraction/README.md) (proposed) | Implementation specs for KB via Hub, single Telegram session owner and the Signals module: gates, cutover, rollback, acceptance criteria |
| [Signals: agent-run pipeline on the VDS](signals-module/agent-pipeline-v1.md) (proposal) | One source contract, plain-language profiles and scoring, `signals.*` MCP tools through Hub, code limits versus agent decisions, overload and recovery example, minimal first version |
| [Hermes and the KB through Hub](hermes-kb-via-hub.md) (proposed) | How Hermes reads and writes the knowledge base only through Hub: one KB MCP with read and write grant profiles, the module write path through `propose`, the ordered build tasks and the last step that switches off direct Supabase access |

## Приоритет при противоречиях

1. `security-v1.md`, `effects-and-approval-v1.md`, `resource-grants-v1.md`, `approval-policy-v1.md` — доверие, права и эффекты.
2. `approval-service-v1.md` — реализация этих правил. Если он противоречит пункту 1, прав пункт 1.
3. `mcp-connector-contract-v1.md` — интерфейсы и словарь.
4. Остальные документы.

Машиночитаемые схемы в `schemas/` — часть спецификации. Если схема и текст расходятся, это баг: правится то, что неверно, и добавляется тест.

Решения, которые ещё принимаются по результатам экспериментов, оформляются как ADR в [`docs/adr/`](../adr/).

Если документы расходятся, это баг документации: правим менее приоритетный документ, а не трактуем в пользу более мягкого требования.

## Соглашения

- **MUST** — обязательно. **SHOULD** — предпочтительно, отклонение нужно записать с обоснованием. **MAY** — допустимо.
- **VERIFY** — утверждение о сторонней системе (ContextForge, FastMCP, провайдер). Его нужно подтвердить тестом на закреплённой версии, прежде чем на него опираться.
- Требования имеют идентификаторы (`SEC-03`, `EFF-05`, `MCC-07`). Тесты в [Conformance Matrix](conformance-matrix-v1.md) ссылаются на них.
- Текст на русском. Идентификаторы, коды ошибок, статусы и поля — на английском.

## Глоссарий

- **Tenant** — изолированный клиент Hub (мы сами или клиент). В ContextForge — team. Данные, credentials и политики одного tenant недоступны другому.
- **Principal** — аутентифицированный субъект: агент (machine principal) или человек (human principal). Имеет неизменяемый ID от identity-провайдера.
- **Capability / tool** — MCP-инструмент, опубликованный через ContextForge.
- **Коннектор** — самостоятельный MCP-сервер для одного домена (KB, Telegram, CRM), работающий поверх существующего backend.
- **Effect** — действие с последствиями вне чтения: отправка, публикация, запись.
- **Intent** — неизменяемая заявка на конкретный эффект с точными параметрами.
- **Approval Service** — наш сервис, который хранит intents, решения людей и управляет исполнением.
- **Effect Executor** — часть Approval Service, единственный, кто может вызвать исполнение эффекта в коннекторе.
- **Execution token** — подписанный короткоживущий одноразовый токен, разрешающий коннектору исполнить ровно один intent.
- **Provider** — внешняя система (Telegram API, CRM, соцсеть).
