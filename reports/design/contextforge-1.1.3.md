# ContextForge v1.1.2 → v1.1.3

Дата: 2026-12-22. Решение владельца: обновить работающий Hub до 1.1.3, A2A в рабочей среде не включать.

**Итог: обновлено, регрессий нет.** Шлюз на hermes-eu-01 работает на 1.1.3 с тем же плагином `gxg_identity` и теми же правилами PDP.

## Источники

- Релизы: [v1.1.3](https://github.com/IBM/mcp-context-forge/releases/tag/v1.1.3) (2026-12-09), [v1.1.4](https://github.com/IBM/mcp-context-forge/releases/tag/v1.1.4) (2026-12-22, последний).
- Образ: `v1.1.3@sha256:527b7e267387f8631d45380fcfec4a25f88e4b5a1a160ec80a1f3a8784f59c0f` (OCI index, API реестра ghcr.io).
- Advisories IBM на 2026-12-22: ни одно не касается 1.1.2 и 1.1.3 (последнее закрыто в 1.0.7).

## Что 1.1.3 меняет для нас

| Изменение | Касается нас? | Проверено |
| --- | --- | --- |
| 3 миграции: `b9d2f4a6c8e1`, `c4e8a1d7f2b9` (A2A cards), `8edbbca3e19d` (отзыв деактивированных API-токенов) | A2A-агентов в базе 0. Все 15 деактивированных токенов уже были отозваны | База пилота, только чтение, до выкатки |
| Привязка REST-tool к gateway только владельцу gateway | Нет: все 79 tools — MCP, REST-tools с чужим владельцем 0 | SQL из release notes |
| Restricted и legacy токены не администрируют платформу | Нет: `pilot_agent_job.py` входит как платформенный админ | Стенд |
| `PUT /tokens` с `is_active=false` отзывает токен; scope неизменяем | Мы так не делаем | — |
| Web UI 0.4.0 сделан под 1.1.3 | `gateway-ui` остаётся 0.3.2 (healthy после выкатки). Переход на 0.4.0 — отдельный шаг | — |

## Стенд

`stand/run.sh` на v1.1.3: fresh, after-restart, after-recreate — 55 из 55 каждый (`reports/conformance/M5.json`, `M11.json`).

## Выкатка на hermes-eu-01

Процедура и скрипты — home-base `infra/hermes-eu-01/hub/README.md`, раздел «ContextForge version». Остановлен только `contextforge`, снимок `pg_dump` снят при остановленном шлюзе, восстановление снимка проверено. После старта: все MCP-серверы Hermes (default и marketer) отдают тот же список tools, `probe_connectors.py` проходит, tool без правила — `Access denied`, анонимный `tools/list` — 401.

## A2A: три наблюдения

Изолированный стенд: три ContextForge (1.1.2, 1.1.3, 1.1.4, без наших плагинов, SQLite), агенты из `a2a-samples` (`multitenancy`, a2a-sdk 1.4.1), два пользователя в одной команде с токенами, как агенты Hub. Вызов через MCP `tools/call`.

| Наблюдение | 1.1.2 | 1.1.3 | 1.1.4 | В апстриме |
| --- | --- | --- | --- | --- |
| Задача `failed` или `input-required` отдаётся как успех (`isError=false`) | да | да | да | [#7785](https://github.com/IBM/mcp-context-forge/issues/7785) открыт, PR [#7927](https://github.com/IBM/mcp-context-forge/pull/7927) открыт (только input-required) |
| Ошибка JSON-RPC агента в HTTP 200 отдаётся как успех | да | да | **исправлено** (`isError=true`) | [#7611](https://github.com/IBM/mcp-context-forge/issues/7611) / PR [#7615](https://github.com/IBM/mcp-context-forge/pull/7615), в 1.1.4 |
| Долгая задача: таймаут tool даёт `-32603 Internal error` без номера задачи | да | да | да | отдельного issue нет; рядом [#6277](https://github.com/IBM/mcp-context-forge/issues/6277) (streaming и таймауты, открыт) |
| Второй пользователь через `ListTasks`/`GetTask` в аргументах tool читает задачу первого вместе с текстом | да | да | да | [#7912](https://github.com/IBM/mcp-context-forge/issues/7912) открыт; PR [#7965](https://github.com/IBM/mcp-context-forge/pull/7965) открыт, меняет только `a2a_service.py`, путь MCP tool не трогает. [#7790](https://github.com/IBM/mcp-context-forge/issues/7790) в 1.1.4 закрывает только REST `/v1/a2a/{id}/tasks` |

Вывод: ни 1.1.3, ни 1.1.4 не делают A2A через шлюз пригодным для Hub. Утечка чужих задач — блокер для любого включения A2A, пока она не закрыта на пути MCP tool.
