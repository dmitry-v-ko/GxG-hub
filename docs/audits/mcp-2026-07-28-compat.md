# Сверка с редакцией MCP 2026-07-28

**Статус:** сверка по спекам, без запуска стенда. Составлено 2026-11-28, переписано после чтения страниц спецификации на modelcontextprotocol.io (версия 2026-07-28 и страницы расширений). Страницы читали субагенты через загрузку страниц, я их выводы не перепроверял; места, помеченные «вывод», — не слова спеки. Всё помеченное «проверить» делает оркестратор реализации на стенде.

## Что сказано в спеке

**Транспорт и версии** ([versioning](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning.md), [streamable-http](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http.md))
- Рукопожатия нет. Каждый запрос несёт в `_meta` обязательные `io.modelcontextprotocol/protocolVersion` и `io.modelcontextprotocol/clientCapabilities`; `clientInfo` и `serverInfo` самоописывающие, на них «SHOULD NOT rely for security decisions».
- `Mcp-Session-Id` убран: сервер новой редакции игнорирует его и не выдаёт; GET и DELETE на endpoint дают 405; `Last-Event-ID` не поддерживается, оборванный запрос клиент повторяет новым `id`. Состояние приложения — только явным идентификатором в аргументах.
- Обязательные заголовки: `MCP-Protocol-Version` на каждом POST, `Mcp-Method` на всех запросах, `Mcp-Name` на `tools/call`, `resources/read`, `prompts/get`. Расхождение заголовка и тела — HTTP 400 и ошибка `-32020` (HeaderMismatch). Посредники, применяющие политику по этим заголовкам, SHOULD проверять версию. Незнакомые `Mcp-Param-{Name}` посредник MUST передать дальше.
- `server/discover` — серверы MUST реализовать, клиенты MAY вызывать.
- **Совместимость:** новый клиент со старым сервером — «Fails»; старый клиент с новым сервером — «Fails»; сервер «двух эпох» работает с обоими. По HTTP клиент шлёт новый запрос и при 400 с нераспознанной ошибкой откатывается на `initialize`, результат кешируется на origin. Вывод: старый ContextForge остаётся доступным для клиентов, которые умеют откат; клиент без отката не подключится.

**Ошибки** ([basic](https://modelcontextprotocol.io/specification/2026-07-28/basic.md)): `-32020` HeaderMismatch, `-32021` MissingRequiredClientCapability, `-32022` UnsupportedProtocolVersion (с `data.supported`); диапазон `-32020…-32099` зарезервирован; `-32002` (ресурс не найден) заменён на `-32602`, клиенты SHOULD принимать `-32002` от старых серверов.

**Tools** ([tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools.md)): `structuredContent` — любой JSON, tool SHOULD также вернуть его сериализацией в `TextContent`; `outputSchema` — сервер MUST выдавать соответствующий результат, клиент SHOULD проверять; у каждого результата `resultType` (`complete` или `input_required`, отсутствие = `complete`); `tools/list` несёт `ttlMs` и `cacheScope`; агрегирующим прокси SHOULD различать имена tools префиксом сервера. Аннотации tools: клиент MUST считать их недоверенными, если сервер не доверенный; **неизменность относительно 2025-11-25 не проверена**.

**Авторизация** ([authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization.md)): MCP-сервер MUST реализовать Protected Resource Metadata (RFC 9728); авторизация необязательна; CIMD — SHOULD; DCR — MAY, deprecated; сервер MUST принимать токены только со своим audience (RFC 8707) и «MUST NOT accept or transit any other tokens». Раздела «token passthrough» нет, ближайшее правило — последнее.

**Уточнения и MRTR** (ядро, [elicitation](https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation), [MRTR](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr.md)): запросы сервера к клиенту заменены ответом `resultType: "input_required"` с `inputRequests` и/или `requestState`; клиент повторяет вызов с `inputResponses` и тем же `requestState`, новым `id`. Только `tools/call`, `prompts/get`, `resources/read`. Сервер MUST NOT слать то, что клиент не заявил; `requestState` — недоверенный, нужна целостность. Форма не для секретов, для них режим URL. Что получает клиент без поддержки — прямо не сказано.

**Tasks** (расширение `io.modelcontextprotocol/tasks`, [страница](https://modelcontextprotocol.io/extensions/tasks/overview), Beta «to Core»): сервер возвращает `CreateTaskResult` (`taskId`, статус, `ttlMs`, `pollIntervalMs`), статусы `working`, `input_required`, `completed`, `failed`, `cancelled`; методы `tasks/get`, `tasks/update`, `tasks/cancel`; задачу создавать до ответа и хранить durably. **Противоречие:** страница — «никогда не возвращать задачу клиенту без заявленной поддержки», changelog — допускает задачи без запроса в каждом вызове. Уточнить по SEP-2663.

**Скиллы** (расширение `io.modelcontextprotocol/skills`, [страница](https://modelcontextprotocol.io/extensions/skills/overview), SEP-2640, Beta, «destination not yet stated»): сервер объявляет расширение в `server/discover`; методы `skills/list` (курсор, `ttlMs`, `cacheScope`), `skills/get` (по `uri`), чтение файлов через `resources/read`, необязательно `resources/directory/read`; у каждого файла в манифесте `uri`, `digest` (`sha256:`), `size`. Серверу SHOULD NOT выдавать больше 512 файлов или 16 MiB на скилл. Хост MUST проверять размер и SHA-256, не загружать файлы заранее, не подменять скилл тем же именем и не считать ресурс скиллом по схеме URI. Это расширение, не ядро (вывод: в changelog 2026-07-28 скиллов нет).

## Где это касается Hub

| # | Место | Что у нас | Риск | Что проверить |
| --- | --- | --- | --- | --- |
| 1 | ContextForge v1.1.1 (ADR-0002) | Стенд и MC-05 на сессионной модели, SDK `mcp` 2.3.0 | Высокий: по спеке «новый клиент ↔ старый сервер» ломается без отката клиента на `initialize` | Какие клиенты (Claude, Claude Code, SDK агентов) откатываются на `initialize`; вышла ли версия ContextForge «двух эпох»; пилот остаётся на текущей редакции до этого |
| 2 | Identity: `X-GxG-Identity` (ADR-0001, вариант C) | Заголовок добавляет плагин шлюза; агент не влияет ни заголовками, ни `_meta` | Средний: `_meta` теперь штатно несёт `clientInfo`, а спека прямо запрещает на него опираться; добавленные шлюзом заголовки не должны противоречить `Mcp-Method`/`Mcp-Name` | SEC-03/MCC-02: подделанные `_meta`, `Mcp-Method`, `Mcp-Name` не меняют tenant и principal; шлюз не создаёт `-32020` на downstream |
| 3 | Токен агента и audience | ContextForge принимает токен агента (aud `mcpgateway-api`), к коннектору идёт свой подписанный заголовок, токен агента дальше не передаётся | Низкий: это совпадает с правилом «MUST NOT transit any other tokens» | Подтвердить, что токен агента нигде не пересылается downstream (тест на заголовок `Authorization` у коннектора уже есть в M11) |
| 4 | Имена tools с префиксом gateway (`telegram-t-ext-test-telegram-ext-call`) | ContextForge префиксует имена | Нет: совпадает с SHOULD для агрегирующих прокси | — |
| 5 | Коннекторы на FastMCP (demo, `gxg-telegram-service`, KB) | Streamable HTTP, FastMCP закреплён | Средний: серверу нужно поддержать запросы без сессии и заголовки | Состояние, привязанное к MCP-сессии (курсоры `participants.collect` — в аргументах, безопасно); апгрейд FastMCP/SDK отдельным PR |
| 6 | MCC-04 `structuredContent` | Результат в `structuredContent` | Низкий | Добавить в контракт: tool SHOULD дублировать JSON в `TextContent`; проверить, что так уже делает FastMCP |
| 7 | MCC-05 ошибки | Словарь MCC-05 в `structuredContent`; шлюз отдаёт `-32603`/`-32602` для невалидных аргументов | Средний: появились `-32020…-32022`, `-32002` заменён на `-32602` | Сопоставление кодов MCP и MCC-05 в спеке; тест, что новые коды не маскируются под ошибки коннектора |
| 8 | Согласование человеком (Approval Service) | Свой канал, `execute` не публикуется (EFF-02) | Низкий | Правило: `input_required` для одобрений не применяется |
| 9 | Долгие сборы (`participants.collect` порциями ≤ 20 с с курсором) | Курсор, лимит 25 с `TOOL_TIMEOUT` | Низкий, но есть выбор: tasks позволили бы не резать вызов | Не менять; вернуться, когда ContextForge поддержит tasks |
| 10 | Исполнитель скриптов (ADR-0007) | Мост через ContextForge | Низкий: без сессий проще | Мост шлёт каждый вызов самодостаточным; `hub.script.run` без `input_required` |
| 11 | Скиллы по MCP | Нет | Возможность, не риск: так можно доставлять агенту инструкции «как работать с Telegram-расширениями» вместе с сервисом | Решение владельца: нужен ли такой канал; требования спеки (дайджест SHA-256, лимиты 512 файлов и 16 MiB, подтверждение манифеста) совпадают с нашей моделью недоверия к данным |
| 12 | Устаревшие функции (roots, sampling, logging) | В спеках не используются | Нет | Логи коннекторов идут в stdout, не через MCP logging |
| 13 | Список tools: `ttlMs`, `cacheScope` | Список закреплён политикой | Низкий | Кеш списка у клиента не должен показывать отозванный tool дольше окна отзыва ≤ 1 мин (AC-M13-03): задать `ttlMs` ≤ 60 с или `cacheScope: private` |

## Решения владельца (2026-11-29)

1. **Когда переходим.** Принято: остаёмся на текущей редакции MCP, пока не выйдет версия ContextForge с поддержкой 2026-07-28 (нужен сервер «двух эпох» или клиенты с откатом на `initialize`). ContextForge не переписываем.
2. **Что делает оркестратор реализации.** Проверить пункты 1, 2, 5, 7, 13 на копии стенда и вернуть отчёт; я после этого правлю MCC-01…MCC-05 и ADR-0002.
3. **Скиллы.** Нужны. Нативно по MCP (`skills/list`, `skills/get`) позже, когда шлюз поддержит расширение; расширение описано поверх редакции 2026-07-28, работа на старой не подтверждена. Сейчас инструкции доставляют `ext.describe`, описания tools и скиллы платформы агентов. Чтобы переход был механическим: файлы скилла лежат в git рядом с кодом коннектора, у каждого файла есть SHA-256 и размер (лимиты 512 файлов, 16 MiB), обновление выкатывается вместе с коннектором.
4. **Tasks.** Нужны, ContextForge ради них не переписываем. Сейчас остаётся `participants.collect` порциями ≤ 20 с с курсором. Запасной путь для tool, который в порции не укладывается: контракт задачи на обычных tools (`start` возвращает `job_id`, затем `status`, `result`, `cancel`) с состояниями как у MCP tasks (working, completed, failed, cancelled). После поддержки tasks в шлюзе `start` заменяется нативным вызовом, агент и тесты остаются прежними. Включаем, когда появится tool, не умещающийся в порции.
5. **Граница.** Реализация, апгрейд ContextForge и FastMCP, запуск стенда — не мои.

## Не проверено

- Страницы 2025-11-25 не сравнивались: неизменность аннотаций tools и точное место `inputResponses` и `requestState` в повторном запросе не подтверждены.
- Страницы `server/discover`, регистрации клиентов и ресурсов не читались.
- Расхождение про tasks (см. выше) и поведение клиента без поддержки уточнений.
- Совместимость ContextForge v1.1.1 с новой редакцией и поведение клиентов Claude при откате: в спеке нет, нужна проверка.
