# GxG MCP Connector Contract v1

**Статус:** единственный нормативный контракт MCP-коннекторов GxG Hub. Реализация и прохождение тестов не подтверждены. 2026-11-20.

MCP — протокол обнаружения и вызова. Этот документ — **профиль GxG поверх MCP**: требования к именам, схемам, identity, результатам, ошибкам, эффектам и тестам. Нестандартные обязательные поля в MCP wire protocol не добавляем. Security context передаётся только доверенным каналом ([SEC-03](security-v1.md#identity)).

## Словарь

### Имена tools

`<domain>.<object>.<verb>`, нижний регистр, точки как разделители: `kb.documents.search`, `telegram.messages.search`, `telegram.message.propose`, `crm.contact.propose_update`.

Глаголы с особым смыслом:

| Глагол | Смысл |
| --- | --- |
| `search`, `get`, `list`, `read`, `collect` | `read` |
| `propose`, `propose_<action>` | Создаёт intent эффекта ([Эффекты](effects-and-approval-v1.md)) |
| `execute`, `reconcile` | Внутренние операции, вызываются только Executor'ом и **никогда не публикуются в ContextForge** |
| `call` | Только в мета-tool'е расширения `<domain>.ext.call` ([MCC-11](#расширения)); вызывает записи реестра класса `read` |
| `describe` | Только в мета-tool'е расширения `<domain>.ext.describe` ([MCC-11](#расширения)); `read`, возвращает схему и класс одной записи реестра |

### Effect class

`read`, `write_reversible`, `external_effect`, `high_risk`. Определения и путь исполнения — в [Эффекты и согласование](effects-and-approval-v1.md#классы-эффектов-и-путь-исполнения).

### Коды ошибок

| Код | Когда | Повторять? |
| --- | --- | --- |
| `invalid_input` | Аргументы не прошли схему или доменную валидацию | Нет |
| `unsupported_version` | Неподдерживаемая версия tool'а или контракта | Нет |
| `unauthenticated` | Нет или невалидна identity | Нет |
| `permission_denied` | Нет права на tool или операцию | Нет |
| `resource_forbidden` | Право на ресурс есть, но не на это действие (например, `read` есть, `propose` нет): существование ресурса вызывающему уже известно. **Нет права на названный ресурс вообще → `not_found`** (GR-17) | Нет |
| `not_found` | Ресурс не существует **или** скрыт правами (не различаем, чтобы не раскрывать существование) | Нет |
| `conflict` | Нарушено предусловие: версия записи, повтор `idempotency_key` с другими параметрами | Нет, нужен новый запрос |
| `effect_disabled` | Эффект выключен: kill switch, tool не включён (запись реестра расширения приравнивается к tool'у) | Нет |
| `rate_limited` | Лимит Hub или провайдера (flood-wait); `retry_after_s` на верхнем уровне ошибки (обязателен) | Да, после паузы |
| `temporarily_unavailable` | Backend или провайдер временно недоступен, запрос **не** выполнен; для `read` — также таймаут после отправки (повтор безопасен) | Да, для `read` |
| `timeout_before_start` | Таймаут с доказательством, что провайдер не получил запрос | Да |
| `outcome_unknown` | Исход эффекта неизвестен | **Никогда автоматически**, только reconciliation |
| `internal_error` | Ошибка коннектора | Для `read` — да, ограниченно |

Прежние коды `forbidden`, `unknown_outcome`, `timeout`, `approval_required`, `approval_rejected`, `approval_expired` не используются. Состояния согласования — это статусы intent'а, а не ошибки.

### Outcome эффекта

`succeeded`, `failed_before_effect`, `outcome_unknown` ([effect-result.schema.json](../../schemas/effect-result.schema.json)).

## Требования

**MCC-01 — Discovery, версии, manifest.**
- Каждый tool MUST иметь стабильное уникальное имя, описание, типизированную `inputSchema` и, если это совместимо с закреплённой версией MCP SDK, `outputSchema`.
- Коннектор MUST иметь manifest (`gxg-manifest.yaml`, схема [gxg-manifest.schema.json](../../schemas/gxg-manifest.schema.json)) со списком tools. Для каждого tool указываются версия (semver), effect class, действие и тип ресурса ([GR](resource-grants-v1.md#действия)), подписи для preview (EFF-30), лимиты и ссылки на схемы. Согласование по умолчанию определяется классом (AP-01), отдельного поля нет.
- Breaking change — новая major-версия tool'а. Старая версия поддерживается до явного вывода.

**MCC-02 — Identity.**
- Каждый вызов MUST быть привязан к проверенным tenant и principal, полученным доверенным каналом ([SEC-03](security-v1.md#identity)).
- Аргументы `agent_id`, `tenant_id`, `approved`, `approval_id`, `user` и любые заголовки от клиента полномочий не дают.
- Без валидных claims — `unauthenticated`.

**MCC-03 — Доступ к ресурсам.**
- Коннектор MUST проверить право на конкретный ресурс **до** получения provider credentials и обращения к провайдеру. Модель прав, формат RID и поиск по многим ресурсам — [Права на ресурсы](resource-grants-v1.md) (GR-01…GR-17).
- Credentials выбираются по проверенному tenant и connection.
- Нет token passthrough, нет общих credentials между tenant'ами.
  - Исключение (решение владельца 2026-11-23): KB-сервис (ADR-0006) использует одну роль базы `gxg_kb_reader` на все tenant'ы одного Supabase-проекта; изоляция — RLS по `gxg.workspace_id`, которую сервис ставит в каждой транзакции, плюс фильтр в SQL. Роль на tenant через `credential_ref` вводится при появлении второго tenant'а.

**MCC-04 — Результаты.**
- Типизированный результат передаётся в `structuredContent` (с дублем в `content` для старых клиентов).
- Поиск MUST соответствовать [search-result.schema.json](../../schemas/search-result.schema.json) или документированной совместимой схеме: ограниченный размер, `next_cursor`, `complete`, `partial_reasons`, `source_refs`.
- Пустой результат — успех, а не ошибка.
- Секреты и внутренние идентификаторы провайдера не возвращаются.

**MCC-05 — Ошибки.**
- Коды из словаря выше передаются в стабильном машиночитаемом виде ([error.schema.json](../../schemas/error.schema.json)). Tool-ошибки возвращаются как MCP tool error (`isError: true`) со `structuredContent` `{code, message, retryable, details?}`. Протокольные ошибки MCP используются только для протокольных проблем.
- `timeout_before_start` — только при доказательстве отсутствия запроса к провайдеру.
- `outcome_unknown` никогда не помечается как `retryable`.

**MCC-06 — Маршрутизация и fallback.**
- Внутри коннектора допустим технический fallback на другой метод или провайдера при `temporarily_unavailable` / `timeout_before_start` / `rate_limited`, но только для `read` и для эффектов до `dispatch`.
- Fallback MUST NOT расширять права, запускать дорогой поиск при валидном пустом результате или повторять эффект после `outcome_unknown`.

**MCC-07 — Эффекты.**
- Tools с классом `external_effect` и `high_risk` публикуются только как `propose`.
- Коннектор реализует внутренние `execute` и `reconcile` по [Эффекты и согласование](effects-and-approval-v1.md) (EFF-04…EFF-08, EFF-18, EFF-19, EFF-25, EFF-30) и HTTP-контракту AS-12…AS-14 из [Approval Service](approval-service-v1.md#контракт-коннектора-для-executorа).
- `write_reversible` вызывается напрямую, но требует `idempotency_key`, проверки ресурса и аудита.

**MCC-08 — Надёжность, стоимость, аудит.**
- Конечные таймауты, лимиты размера ответа и батча, rate/cost limits, учёт flood-wait провайдера.
- **Таймаут вызова меньше `TOOL_TIMEOUT` шлюза** (решение владельца 2026-11-26). ContextForge v1.1.1 обрывает любой MCP-tool по одному общему `TOOL_TIMEOUT` = 25 с; своего таймаута на tool у него нет. Поэтому `limits.timeout_s` каждого tool'а в manifest и каждой записи реестра (MCC-11) — меньше 25 с (схемы `gxg-manifest` и `gxg-capabilities` это проверяют), а у Telegram-сервиса — не больше 20 с. Работа, которая дольше, делится на ограниченные порции: вызов возвращает курсор, следующий вызов продолжает (`*.collect`). Таймаут `ext.call` не больше 20 с и не меньше таймаута любой своей записи.
- Корреляция `request_id`, `intent_id`, `business_task_id` во всех логах.
- Редакция credentials, текстов сообщений и персональных данных ([SEC-18](security-v1.md#аудит)).

**MCC-09 — Health.**
- `GET /healthz` (жив) и `GET /readyz` (готов). Для всех коннекторов: backend доступен и загружен валидный bundle (GR-12). Только для коннекторов с effect tools (`executes_via` в manifest): ещё Approval Service и JWKS. Read-only коннектор не зависит от Approval Service. Без раскрытия конфигурации.

**MCC-10 — Публикация.**
- Коннектор регистрируется в ContextForge только после прохождения тестов соответствующего этапа [Conformance Matrix](conformance-matrix-v1.md).
- Effect tools регистрируются выключенными ([SEC-21](security-v1.md#аварийные-выключатели)).

## Расширения

**MCC-11 — Ядро и расширения (реестр возможностей).** Применяется, когда у домена больше нескольких десятков операций (например, Telegram). Коннектор SHOULD публиковать небольшое **ядро** (4–8 полностью типизированных tools) и MAY добавить расширение из трёх мета-tools:

- `<domain>.ext.search` (`read`): по запросу возвращает короткий ограниченный список подходящих записей реестра;
- `<domain>.ext.describe` (`read`): возвращает схему и класс одной записи;
- `<domain>.ext.call` (`read`): выполняет запись реестра.

Требования к реестру:

1. **Реестр — явный allowlist** (`gxg-capabilities.yaml` рядом с manifest). Автогенерация реестра «из всего SDK» без ручной классификации запрещена. Операции, которых нет в реестре, недоступны. Сырой вызов провайдера (например, произвольный `invoke`) в реестр не включается.
2. Каждая запись MUST иметь: уникальное имя, версию, описание, `input_schema`, `effect_class`, `action` и тип ресурса (как у tool в manifest), `enabled_default` (по умолчанию `false`) и лимиты.
3. **`ext.call` исполняет только записи класса `read`.** Записи `write_reversible`, `external_effect` и `high_risk` в реестре MAY существовать только как описание, а вызов такой записи через `ext.call` MUST возвращать `permission_denied` с указанием на соответствующий `propose`-tool ядра. Эффекты идут исключительно по [propose → approve → execute](effects-and-approval-v1.md).
4. `ext.call` проходит те же проверки, что обычный tool: identity (MCC-02), право на конкретный ресурс до обращения к провайдеру (MCC-03), лимиты и аудит (MCC-08). В аудите фиксируется **имя записи реестра**, а не только `ext.call`.
5. **Права выдаются на группы, не на «всё».** Допустимы гранты на класс или подгруппу (`telegram.ext:read`, `telegram.ext:read:members`). Грант на все расширения без указания класса недопустим. Новая запись реестра включается для tenant'а отдельным решением (`enabled_default: false`), даже если группа уже выдана.
6. Операции, опасные для учётной записи провайдера (смена пароля или 2FA, завершение сессий, экспорт сессии, удаление аккаунта), в реестр не попадают никогда.
7. Тесты соответствия: (а) у каждой записи есть класс эффекта; (б) `ext.call` отказывает вне права на ресурс; (в) `ext.call` отказывает для записей не-`read`; (г) запись, не включённая для tenant'а, возвращает `effect_disabled`; (д) неизвестное имя возвращает `not_found`.
8. Популярные записи по данным аудита MAY переводиться в ядро с полной схемой, новым tool'ом и новой версией manifest.

## Пример manifest

```yaml
connector: telegram
version: 1.0.0
contract: gxg-mcp-connector/v1
tools:
  - name: telegram.messages.search
    version: 1.0.0
    effect_class: read
    action: read                     # действие для GrantResolver
    resource: { type: chat, scope: list }   # поиск по набору allowed()
    input_schema: schemas/messages-search.input.json
    output_schema: ../../schemas/search-result.schema.json
    limits: { max_results: 50, timeout_s: 20 }
  - name: telegram.message.propose
    version: 1.0.0
    effect_class: external_effect
    action: propose
    resource: { type: chat, from_arg: chat_id, resolve: backend }
    executes_via: telegram.message.execute   # внутренний, не публикуется
    input_schema: schemas/message-send.input.json
    limits: { max_text_len: 4096 }
```

## Существующие системы

- **KB:** у неё уже есть MCP. Проводим аудит и, если нужно, делаем тонкий wrapper. Не считаем, что текущие ключи read/write/admin разделяют агентов и tenant'ов, пока это не проверено.
- **Telegram:** session-owner остаётся прежним. Сначала только чтение, `propose` выключен до этапа C.
- **Signals:** состояние остаётся в Signals; сбор и действия идут через Hub ([Интеграция](service-integration-v1.md)).

## Ссылки

- [MCP specification 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25)
- [MCP authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
- [ContextForge](https://github.com/IBM/mcp-context-forge)

## Разметка upstream-сервера

> **Принято владельцем 2026-12-02** (решения Q1–Q6 — варианты по умолчанию; [оценка и решения](../../reports/design/universal-approval.md), [EFF-34…EFF-40](effects-and-approval-v1.md#эффекты-обычного-mcp-сервера)). MCC-01…MCC-11 для коннекторов не меняются.

**MCC-12 — upstream MCP-сервер без доработки.**
- Сервер, который не реализует этот контракт, подключается через шлюз ContextForge как есть. Hub описывает его инструменты разметкой: `connectors/<id>/gxg-manifest.yaml` с `contract: gxg-upstream-mcp/v1` (тот же загрузчик, lint и diff, решение Q6).
- Для каждого инструмента: `name` (`<domain>.<tool>.propose` для фасада или `<domain>.<tool>.<verb>` для `read`), `upstream_tool` (имя на сервере), `version`, `effect_class`, `action` (`propose` или `read`), `resource` (`type`, `path` — JSON-путь в аргументах, например `$.to`, `normalize`), `forbidden_args`, `input_schema` и `input_schema_sha256`, по желанию `preview` и `receipt_path`.
- Неразмеченный инструмент — `high_risk`, агенту закрыт (EFF-34). Класс не `read` без `resource.path` — ошибка lint.
- **Граница.** Обычный MCP получает проверку прав на ресурс при `propose`, политику, квоты, kill switch и аудит. Он **не** получает: ограничение результата чтения (GR-16), исполнение ровно один раз и автоматический `reconcile`. Нужно что-то из этого — пишется коннектор по MCC.

Пример (условный: имена инструментов Gmail MCP не проверены):

```yaml
connector: gmail
version: 1.0.0
contract: gxg-upstream-mcp/v1
tools:
  - name: gmail.send_email.propose
    upstream_tool: send_email
    version: 1.0.0
    effect_class: external_effect
    action: propose
    resource: { type: recipient, path: "$.to", normalize: lower }
    forbidden_args: [cc, bcc]
    input_schema: schemas/send_email.input.json
    input_schema_sha256: "<sha256 канонической inputSchema>"
    preview: { title: "Письмо из Gmail", fields: { to: "Кому", subject: "Тема", body: "Текст" } }
```

## Служебный API настройки

> **Проект, не принято** (2026-12-02, [оценка и вопросы](../../reports/design/connector-setup-ui.md)). До решения владельца действует как есть: мастер Telegram в Hub (`/operator/telegram`).

**MCC-13 — шаги настройки описывает коннектор (`gxg-connector-setup/v1`).**
- Коннектор, которому нужна настройка человеком (вход в аккаунт провайдера, выбор scope), MUST описывать её сам через служебный API, а не через код в Hub. Hub рисует шаги на общей странице (AS-36) и не знает их смысла.
- Методы на служебном порту, только private network: `GET /internal/v1/setup` → текущий шаг (Setup-view); `POST /internal/v1/setup/{step}` с `{action, values, rev}` → следующий шаг или Setup-error. Каждый запрос — service JWT (`iss=approval-ui`, `aud=<id коннектора>`, AS-06) и `X-GxG-Operator`. Без валидного JWT — 401.
- Setup-view: `contract`, `title`, `status` (`needs_input` | `working` | `done` | `blocked`, `text`), `step` (`id`, `rev`, `title`, `text`, `progress`, `fields`, 1–4 `actions`, по желанию `output` — блок только для показа, например YAML), `summary` (≤ 10 пар для показа).
- Типы полей — только `text`, `secret`, `select`, `multiselect`, `confirm`. Варианты выбора — не больше 200 за ответ; поиск — параметры `q` и `field` в `GET`, фильтрует коннектор; уже выбранные варианты возвращаются всегда.
- Состояние шагов хранит коннектор. Устаревший `rev` — 409 `stale_step`.
- Setup-error: `{code, message ≤ 200, field?}`, коды из словаря MCC-05 плюс `stale_step`.
- Окончательные проверки ввода (формат, смысл, пределы scope) делает коннектор; проверки Hub — только удобство.
- Значения полей `secret` коннектор MUST NOT возвращать ни в каком ответе и MUST NOT логировать. Остальные введённые значения редактируются в логах по SEC-18.
- Коннектор пишет аудит каждого шага с `X-GxG-Operator`, без значений полей (MCC-08).
- Ответы проходят схему `schemas/connector-setup.schema.json` (contract-тест в CI коннектора).
- Для upstream-сервера (MCC-12) служебного API нет: шаги разметки MAY отдавать встроенный провайдер Hub в том же формате. Результат разметки — черновик `gxg-manifest.yaml` для PR, а не запись: смена разметки — расширение прав (GR-28).
