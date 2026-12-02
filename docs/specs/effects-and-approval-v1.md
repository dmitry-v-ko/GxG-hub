# GxG Hub — эффекты и согласование v1

**Статус:** нормативная целевая модель, не реализована. 2026-11-20. Заменяет прежние `approval-state-machine-v1.md` и схему «Action Gate в `tool_pre_invoke`».

## Принцип

**Агент не может исполнить внешний эффект. Он может только предложить его.**

1. Агент вызывает `<domain>.<object>.propose(...)`. Коннектор проверяет права, валидирует и канонизирует параметры, и Approval Service сохраняет неизменяемый **intent**.
2. Политика решает, нужно ли решение человека. Если нужно, человек получает уведомление в боте и принимает решение в Web UI.
3. **Effect Executor** атомарно резервирует одобренный intent и вызывает в коннекторе `execute`, предъявляя подписанный одноразовый **execution token**.
4. Коннектор проверяет токен, обращается к провайдеру не более одного раза и возвращает результат.
5. Агент или бизнес-сервис узнаёт результат по `intent_id`.

Почему не плагин в ContextForge: см. [Целевая платформа](target-platform-v1.md#почему-так).

## Классы эффектов и путь исполнения

| Effect class | Путь | Согласование по умолчанию | Примеры |
| --- | --- | --- | --- |
| `read` | Прямой вызов tool | Не требуется | `kb.search`, `telegram.thread.read` |
| `write_reversible` | Прямой вызов tool с `idempotency_key` и аудитом | Не требуется. Если политика tenant требует согласования, tool публикуется только в форме `propose` | Черновик в KB, внутренняя заметка |
| `external_effect` | Только `propose` → `execute` | **Требуется.** Tenant может задать правила авто-одобрения: allowlist получателей, лимиты частоты и объёма | Отправка в Telegram, запись в CRM, публикация |
| `high_risk` | Только `propose` → `execute` | **Требуется**, step-up у approver'а, по политике два approver'а. Авто-одобрение запрещено | Массовая рассылка, деньги, удаление, необратимые действия |

- **EFF-01.** Effect class задаётся в manifest tool'а ([MCC-01](mcp-connector-contract-v1.md#требования)), а не аргументом. При сомнении выбирается более строгий класс.
- **EFF-02.** Для `external_effect` и `high_risk` в каталоге ContextForge публикуется только `propose`. Tool `execute` не регистрируется в ContextForge, а правило `unified_pdp` дополнительно запрещает агентам любые `*.execute`.
- **EFF-03.** Авто-одобрение по правилу записывается как решение с `decided_by = policy:<первый rule_id из rule_ids>@<bundle_version>`. Путь исполнения тот же, через Executor и токен.

## Поток

```mermaid
sequenceDiagram
  participant Ag as Агент / Signals
  participant CF as ContextForge
  participant C as Коннектор
  participant AS as Approval Service
  participant H as Человек (бот + Web UI)
  participant EX as Effect Executor
  participant P as Provider

  Ag->>CF: telegram.message.propose(chat, text, idempotency_key)
  CF->>C: вызов + подписанная identity
  C->>C: права на ресурс, валидация, канонизация, хеш
  C->>AS: POST /v1/intents (service auth)
  AS->>AS: политика → pending_approval
  AS-->>C: intent_id, status
  C-->>Ag: {intent_id, status: pending_approval}
  AS->>H: бот: «новая заявка» + ссылка
  H->>AS: Web UI: approve (вход, CSRF, step-up при необходимости)
  AS->>EX: intent approved (outbox)
  EX->>AS: атомарно reserve → execution_id
  EX->>C: POST execute(args) + execution token
  C->>C: проверить токен, хеш args, права, kill switch
  C->>AS: POST /v1/executions/{id}/dispatch (CAS reserved→dispatching)
  C->>P: вызов с provider idempotency key
  P-->>C: квитанция
  C-->>EX: effect result
  EX->>AS: complete → succeeded
  Ag->>CF: effects.status(intent_id)
  CF->>AS: статус (проверка tenant/requester)
  AS-->>Ag: succeeded + result
```

## Tools, доступные агентам

| Tool | Владелец | Назначение |
| --- | --- | --- |
| `<domain>.<object>.propose` | Коннектор | Создать intent. Возвращает `intent_id` и `status` (`pending_approval` или `approved`) |
| `effects.status` | Approval Service | Статус intent'а и результат исполнения |
| `effects.cancel` | Approval Service | Отменить свой intent, пока он не перешёл в `reserved` |

Агент видит только intents своего tenant и только те, где он requester, если политика не разрешает больше.

## Шаг 1: propose

- **EFF-04.** Коннектор перед созданием intent'а проверяет identity, права principal'а на connection и ресурс и валидность аргументов по `inputSchema`, а затем канонизирует параметры.
- **EFF-05.** Канонизация: нормализованный JSON (строки в Unicode NFC, без float для денежных сумм — целые минорные единицы или строки, вложения как SHA-256), сериализация по [RFC 8785 (JCS)](https://www.rfc-editor.org/rfc/rfc8785). Хешируется SHA-256 от `{tool_key, tool_version, tenant_id, connection_id, resource_id, args}`. Float запрещены, целые — в диапазоне ±(2⁵³−1). Реализации MUST воспроизводить [тестовые векторы](../../schemas/test-vectors/canonical-hash.json).
- **EFF-06.** Коннектор формирует `preview` — человекочитаемое представление эффекта для UI (получатель, полный текст, изменяемые поля CRM с diff). Preview строится из канонических args, а не из текста агента.
- **EFF-07.** Intent неизменяем. Любое изменение параметров — новый intent и новое согласование.
- **EFF-08.** Идемпотентность propose: уникальность по `(tenant_id, requester_principal, idempotency_key)` (решение владельца 2026-11-21): у каждого requester'а своё пространство ключей, чужой ключ нельзя ни занять, ни прочитать. Повтор того же requester'а с тем же хешем возвращает существующий intent, с другим хешем — ошибку `conflict`. `idempotency_key` не даёт полномочий, это только ключ дедупликации. Ключ — 8–256 символов. Signals передаёт `signals:<action_candidate_id>:v<version>`. Если агент ключ не передал, коннектор **обязан** сгенерировать его сам (в `intent-create` поле обязательно), и тогда дедупликации между повторами propose нет.

Intent соответствует [effect-intent.schema.json](../../schemas/effect-intent.schema.json). Полные args хранятся в защищённом хранилище Approval Service (`args_ref`), в аудит попадает только хеш.

## Шаг 2: политика и решение человека

- **EFF-09.** Политика вычисляется в Approval Service по `tenant`, `tool`, `effect_class`, `resource`, `requester` и правилам tenant ([формат и алгоритм](approval-policy-v1.md)). Результат фиксируется вместе с `policy_version`. Политика может только ужесточать умолчания из таблицы выше, кроме явно разрешённых правил авто-одобрения для `external_effect`.
- **EFF-10.** Решение принимает человек с ролью `approver` в tenant intent'а. Self-approval и cross-tenant approval запрещены (SEC-07).
- **EFF-11.** Решение привязано к `intent_id` и `canonical_args_hash` и записывается условно: только если intent всё ещё `pending_approval` (оптимистичная блокировка по версии). Устаревший экран UI не может одобрить изменившийся или уже решённый intent.
- **EFF-12.** Для `high_risk` при включённом кворуме нужны два решения `approve` от разных людей. Одно `reject` отклоняет intent.

### Уведомление и UI

- **EFF-13. Notify-бот** — отдельный Telegram-бот, а не пользовательская сессия Telegram-коннектора. Он присылает approver'у: tenant, tool, кто запросил, короткое описание, срок и ссылку в Web UI. Бот не умеет одобрять: кнопки в нём только открывают UI. Исключение: изменения прав через [hub-admin](hub-admin-v1.md) (HA-07) approver подтверждает кнопкой в боте; на intents эффектов это не распространяется. Привязка Telegram-аккаунта к approver'у делается одноразовым кодом из UI.
- **EFF-14.** Уведомление — подсказка, а не источник истины. Если бот недоступен, заявки всё равно видны в UI в списке «ожидают решения».
- **EFF-15. Approval Web UI:**
  - вход через OIDC или passkey, сессия с `HttpOnly`/`Secure`/`SameSite=Strict` cookie, CSRF-токен на каждое решение;
  - карточка показывает preview, точные канонические параметры, requester'а, `business_task_id`, причину согласования (правило политики), срок;
  - для `high_risk` — step-up повторной аутентификацией перед решением;
  - массового одобрения для `external_effect` и `high_risk` в v1 нет;
  - перед отправкой решения UI перечитывает текущий статус.

## Шаг 3: исполнение

- **EFF-16.** Executor забирает одобренные intents из outbox Approval Service и **атомарно резервирует** исполнение в одной транзакции. Условия: intent `approved`, не истёк, не отменён, kill switch не активен, нет активного исполнения. Обеспечивается уникальным ограничением, а не схемой «прочитать, потом записать».
- **EFF-17.** Executor читает args из защищённого хранилища, выпускает execution token и вызывает `execute` коннектора по внутренней сети.
- **EFF-18.** Коннектор в `execute` MUST:
  1. проверить подпись токена (известный `kid`), `iss`, `aud` = свой ID, `exp`, отсутствие `jti` в локальном кеше;
  2. пересчитать хеш полученных args и сравнить с `ahs`;
  3. проверить, что `tool`, `connection`, `resource` и `tenant` из токена соответствуют его конфигурации, и что право requester'а `propose` на ресурс не отозвано по текущему grants bundle ([GR](resource-grants-v1.md));
  3a. проверить собственные лимиты отправки (квота, известный flood-wait); при превышении — ответ 429 `rate_limited` с `retry_after_s` без `dispatch` (AS-12a, T12b);
  4. вызвать `POST /v1/executions/{id}/dispatch` — атомарный переход `reserved → dispatching`, внутри которого Approval Service проверяет и kill switch (AS-05). Только успешный ответ разрешает обращение к провайдеру;
  5. вызвать провайдера один раз, передав **ключ идемпотентности провайдера = `intent_id`**, если провайдер поддерживает идемпотентность. Не `idempotency_key` агента: после EFF-08 он уникален только в паре с requester, и два requester'а одного tenant'а с одинаковым ключом схлопнулись бы у провайдера в один эффект. `intent_id` уникален глобально и не меняется между попытками (решение оркестратора по поручению владельца, 2026-11-22).
- **EFF-19.** Коннектор возвращает результат по [effect-result.schema.json](../../schemas/effect-result.schema.json). Executor записывает результат (переходы T11–T13, включая T12a и T12b, в [Approval Service](approval-service-v1.md#статусы-intentа-и-переходы)).

### Execution token

JWS (EdDSA/Ed25519), compact serialization, `typ: gxg-exec+jwt`. Claims: [execution-token.schema.json](../../schemas/execution-token.schema.json). Ключи и ротация — AS-09…AS-11.

| Claim | Значение |
| --- | --- |
| `iss` | `gxg-executor` |
| `aud` | ID коннектора |
| `sub` | `intent_id` |
| `jti` | `execution_id` (уникален на попытку) |
| `ten` | `tenant_id` |
| `req` | requester principal |
| `tool` | `tool_key@tool_version` |
| `con` | `connection_id` |
| `res` | `resource_id` |
| `ahs` | `canonical_args_hash` |
| `idk` | `idempotency_key` |
| `iat`, `exp` | `exp − iat ≤ 60 с` |

- **EFF-20.** Токен — не единственная защита от повторов. Одноразовость обеспечивает CAS `dispatch` в Approval Service, локальный кеш `jti` — дополнительный слой.
- **EFF-21.** Токен не передаётся агенту, не логируется и не попадает в ответы tools.

## Состояния intent'а

Полная таблица переходов (кто, при каком условии, с какими побочными эффектами) — [Approval Service → T1…T18](approval-service-v1.md#статусы-intentа-и-переходы). Обзор:

```text
                    ┌─reject──> rejected
                    ├─expire──> expired
                    ├─cancel──> cancelled
pending_approval ───┤
                    └─approve─> approved ──reserve──> executing ──> succeeded
                                  ▲  │                  │  │
                  lease без       │  ├─expire──> expired│  ├─failed_before_effect, попытки кончились ──> failed
                  dispatch,       │  └─cancel──> cancelled  │
                  failed_before_  └─────────────────────┘  └─outcome_unknown ──reconcile──> reconciled_succeeded
                  effect с запасом попыток                                            └──> reconciled_failed
```

- **EFF-22.** Авто-одобренный intent создаётся сразу в статусе `approved`.
- **EFF-23.** `failed_before_effect` ставится только при доказательстве, что провайдер не получил запрос: ошибка до отправки или явный отказ провайдера без эффекта. Повтор допустим не более `max_attempts` раз (по умолчанию 3) в пределах окна исполнения, с новым `execution_id` и тем же ключом идемпотентности провайдера (`intent_id`, EFF-18 п.5). Ответ `rate_limited` до `dispatch` попыткой не считается (AS-12a).
- **EFF-24.** Таймаут, обрыв или падение после `dispatch` дают `outcome_unknown`. Автоматического повтора нет.
- **EFF-25.** Reconciliation: Executor вызывает `reconcile` коннектора (поиск операции у провайдера по ключу идемпотентности провайдера = `intent_id` или `provider_operation_id`). Если провайдер не позволяет проверить, intent остаётся `outcome_unknown` и показывается в UI для ручного разбора. Человек отмечает исход с обоснованием.
- **EFF-26.** Отмена и отзыв действуют до `reserved`. После `dispatching` отменить эффект нельзя, можно только зафиксировать исход.
- **EFF-27.** `approved` — только предусловие. Статус эффекта определяют `succeeded` / `reconciled_succeeded` с квитанцией провайдера.

## Сроки по умолчанию

| Параметр | Значение | Где меняется |
| --- | --- | --- |
| Ожидание решения (`pending_approval` → `expired`) | 24 ч | Политика tenant/tool |
| Окно исполнения после одобрения | 1 ч | Политика |
| Lease резервирования (reserve → dispatch) | 60 с | Конфигурация Executor |
| Lease исполнения (dispatch → результат) | `dispatch_timeout_s` tool'а + 30 с (по умолчанию 90 с) | Manifest коннектора |
| Срок execution token | 60 с | Конфигурация Executor |
| `max_attempts` для `failed_before_effect` | 3 | Политика tool |

## Уведомление requester'а

- **EFF-28.** Источник истины — `effects.status`. Бизнес-сервис MAY подписаться на подписанные webhooks смены статуса (подпись и dedupe по `event_id` — AS-21…AS-23), но MUST уметь восстанавливаться опросом.
- **EFF-29.** MCP-вызов `propose` возвращается сразу. Hub не держит соединение в ожидании человека.

## Preview

Preview — то, что видит человек перед решением. Это ключевая точка защиты от подмены смысла, поэтому формат строгий: [preview.schema.json](../../schemas/preview.schema.json).

- **EFF-30.** Preview строит коннектор детерминированно из канонических args и данных backend'а (например, название чата по ID). Заголовок и подписи полей берутся из manifest, значения — из args.
- **EFF-31.** UI выводит все значения как **plain text**: без markdown и HTML, без автоссылок. Длинный текст показывается полностью (с прокруткой), без обрезания.
- **EFF-32.** UI делает видимыми невидимые и опасные символы: управляющие bidi (U+202A–U+202E, U+2066–U+2069), нулевой ширины (U+200B–U+200D, U+FEFF), прочие управляющие. Они показываются как отмеченные коды `⟦U+202E⟧`, а их наличие добавляет предупреждение.
- **EFF-33.** Под preview всегда доступны канонические args как есть (JSON). Если они противоречат preview, это ошибка коннектора и повод отклонить заявку.

## Внутренний API и реализация

Модель данных, переходы, API, аутентификация сервисов, UI, бот, webhooks, хранение и администрирование — в [Approval Service v1](approval-service-v1.md). Политика согласования и квоты — в [Политика согласования v1](approval-policy-v1.md).

## Связь с Signals

`ActionCandidate` в Signals отображается на intent через `business_task_id = action_candidate_id` и `idempotency_key = action_candidate_id:version`. Signals остаётся владельцем кандидата и `Outcome`, а результат получает через `effects.status` или webhook. Подробнее: [Интеграция сервисов](service-integration-v1.md#signal-intelligence).

## Схемы

[effect-intent](../../schemas/effect-intent.schema.json), [effect-result](../../schemas/effect-result.schema.json), [intent-create](../../schemas/intent-create.schema.json), [intent-status](../../schemas/intent-status.schema.json), [approval-decision](../../schemas/approval-decision.schema.json), [execution-token](../../schemas/execution-token.schema.json), [execute-request](../../schemas/execute-request.schema.json), [reconcile-result](../../schemas/reconcile-result.schema.json), [intent-event](../../schemas/intent-event.schema.json), [preview](../../schemas/preview.schema.json), [approval-policy](../../schemas/approval-policy.schema.json). Тестовые векторы канонизации (EFF-05): [canonical-hash.json](../../schemas/test-vectors/canonical-hash.json).

## Проект: эффекты обычного MCP-сервера

> **Проект, не принято** (2026-12-02, [оценка и вопросы](../../reports/design/universal-approval.md)). До решения владельца раздел не нормативен. Ничего выше не меняет: путь MCC (коннектор отдаёт `propose`, `execute`, `reconcile`) остаётся как есть.

Цель: та же цепочка propose → политика → исполнение для upstream MCP-сервера, который не знает о GxG (например, «родной» Gmail MCP). Сервер не дорабатывается. Утверждение делает Hub.

- **EFF-34. Разметка, а не пометки сервера.** Класс эффекта и путь к ресурсу каждого инструмента upstream задаёт Hub в разметке сервера ([MCC-12](mcp-connector-contract-v1.md#проект-разметка-upstream-сервера)). Аннотации сервера (`readOnlyHint`, `destructiveHint` и т.п.) Hub не учитывает. Неразмеченный инструмент считается `high_risk`: агенту он закрыт, и фасад для него не публикуется, пока его не разметят (вопрос Q4).
- **EFF-35. Фасад.** Для каждого размеченного инструмента с классом не `read` агенту доступен только фасад `<domain>.<tool>.propose` в `approval-mcp` со схемой входа из разметки. Сырой инструмент агентам запрещён (AS-35). `write_reversible` у upstream тоже идёт через фасад (политика даёт `not_required`, исполнение сразу; вопрос Q5). `read` вызывается напрямую, как сейчас; ограничить результат чтения Hub не может, для этого нужен коннектор по MCC.
- **EFF-36. Шаг propose в фасаде.** Фасад делает то же, что коннектор в EFF-04…EFF-08: identity по SEC-03; проверка входа по схеме разметки; отказ, если есть аргумент из `forbidden_args`; ресурс по `resource.path` → RID (GR-26) → `check(propose)`; канонизация и хеш (EFF-05); preview (EFF-37); `POST /v1/intents` (T1). Ответ — сразу `{intent_id, status}` (EFF-29), поэтому таймаут шлюза 25 с не мешает.
- **EFF-37. Карточка по схеме.** Preview строит фасад детерминированно из канонических args: `title` — из разметки (`preview.title`) или `«<server>: <tool>»`; `target` — значение ресурса и RID; `fields` — аргументы верхнего уровня по порядку схемы, подпись из `preview.fields` разметки или имя аргумента, строки длиннее 200 символов — `multiline`, объекты и массивы — JSON-текстом. EFF-31…EFF-33 действуют без изменений. Шаблон в разметке — по желанию.
- **EFF-38. Исполнение «не больше одного раза».** Драйвер `upstream_mcp` executor'а (AS-33) после reserve сам вызывает `dispatch` (T9: CAS `reserved → dispatching` и kill switch внутри), затем **один раз** вызывает сырой инструмент с сохранёнными args. Автоповтора после `dispatch` нет; повторной попытки при `failed_before_effect` нет (`max_attempts` = 1). Гарантия — **не больше одного раза**, а не «ровно один раз», как у MCC: ключа идемпотентности провайдера нет.
- **EFF-39. Исходы.** Ответ без `isError` — `succeeded`, `operation_id` = `intent_id`, квитанция — `provider_receipt_ref` из ответа, если разметка указывает поле. Отказ до `dispatch` (нет связи с шлюзом до отправки, расхождение хеша схемы — AS-34) — T12a. Таймаут, обрыв, любая ошибка после `dispatch` и ответ с `isError: true` — `outcome_unknown` (вопрос Q2). Неясный исход разбирает человек в UI (T18).
- **EFF-40. Хук reconcile.** Для конкретного сервера можно добавить в Hub хук `reconcile` (например, для Gmail — поиск в «Отправленных» по `Message-ID`, который проставил Hub). Хук только читает и отвечает по [reconcile-result](../../schemas/reconcile-result.schema.json); дальше работают T15–T17. Без хука `outcome_unknown` сразу уходит в ручной разбор.
