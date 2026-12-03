# GL-6: ContextForge v1.1.1 → v1.1.2 и новый web UI

Дата: 2026-12-03. Срок задачи: 2027-01-20. Встроенная админка ContextForge поддерживается до 2027-01-27.

**Итог: блокеров нет.** Обновление и web UI — в этом PR. Живых операций не было: Railway, Tailscale и Supabase не трогались.

## Источники

- Релиз и CHANGELOG: `github.com/IBM/mcp-context-forge/releases/tag/v1.1.2`, `CHANGELOG.md` (раздел `[1.1.2]`).
- Код: пакеты `mcp-contextforge-gateway` 1.1.1 и 1.1.2 из PyPI, сравнение файлов (`diff -r`).
- Образы: digest'ы получены через API реестра ghcr.io. Слои `contextforge-web-ui:0.3.2` прочитаны без запуска.
- Web UI: `README.md`, `docs/DOCKER.md`, `.env.example`, `Dockerfile`, `server/src/config.ts`, страница релизов.

Факты:
- после v1.1.1 (2026-11-10) вышла только v1.1.2 (2026-11-25);
- v1.1.2 — `sha256:63eaf2348f4008ba5427dd2e52da7321dcfb4f89b97ddbfef111deb8f6e41ef2`, OCI index.

## Что v1.1.2 меняет для нас

| Изменение | Касается нас? | Что делаем |
| --- | --- | --- |
| 11 новых миграций Alembic: A2A, sigv4, SSO CA, утверждение OAuth серверов, jq→CEL, audit | Да, схема БД `contextforge-db`. Миграции добавляют колонки или переписывают данные A2A и фильтров, которых у нас нет. Для `b7e291a4c630` и `f2c3d4e5a6b7` есть downgrade | Перед выкаткой на пилот — снимок БД (см. «Выкатка»). Откат — образ v1.1.1 плюс `alembic downgrade` или восстановление из снимка |
| Rust-сайдкары удалены | Нет: мы их не включали, переменных `RUST_*` у нас нет | — |
| Поле `mcpServerId` в ответах | Нет. Это дополнительный псевдоним `gatewayId` в REST (`ToolRead`, `ResourceRead`, `PromptRead`, refresh, impact preview). `gatewayId` остаётся. MCP-ответы `/servers/<id>/mcp` и имена инструментов не меняются | `pilot_agent_job.py` читает `gatewayId`, правок не нужно |
| A2A `skills` | Нет, A2A не используем | — |
| Утверждение OAuth администратором | Нет. Касается OAuth **виртуальных серверов** (сервер как OAuth resource, `servers.oauth_config`), а не OAuth upstream-шлюза. `gmail-t-pilot` — шлюз с authorization code: путь `/oauth/callback` и токены по пользователю не затронуты. Агенты ходят с API-токенами ContextForge, а не с токенами внешнего IdP | — |
| Фильтры ответов на CEL | Нет. Это `tools.jsonpath_filter`, а не плагины. Фильтров у нас нет | — |
| Смена пароля отзывает все API-токены пользователя (`PASSWORD_RESET_INVALIDATE_SESSIONS=true`) | **Да.** `pilot_agent_job.py setup` на повторном запуске сбрасывал пароль агента. На v1.1.2 это мгновенно отзывает действующий токен агента, ещё до того, как новый дойдёт до Signals или Hermes | Исправлено: существующему пользователю-агенту пароль не меняется. Новый токен выпускается как раньше |
| Права администратора только глобальные (#7554) | Нет: `PLATFORM_ADMIN_EMAIL` — глобальный админ | — |
| `X-Forwarded-*` доверяются только от `FORWARDED_ALLOW_IPS` (по умолчанию loopback) | Нет: `tailscale serve` проксирует с 127.0.0.1 | — |
| `IDENTITY_SIGN_CLAIMS` требует свой секрет | Нет: `IDENTITY_PROPAGATION_ENABLED=false` (ADR-0001), по умолчанию `false` | — |
| Плагины (`cpex`, хуки, `plugins.yaml`) | В релизе изменений нет. Требование `cpex>=0.1.4` не изменилось. Вызов `tool_pre_invoke` в `tool_service.py` устроен так же | Проверку даёт job `m5-stand`: `gxg_identity` (MC-01…MC-04) и `unified_pdp` (SC-01…SC-10) на v1.1.2 |
| Наши переменные окружения | Все на месте в `config.py` 1.1.2: SSRF, `AUTH_CACHE_REVOCATION_TTL`, rate limit, UI и admin API | — |
| PDP: префиксные и исходные имена | Именование инструментов в 1.1.2 не менялось | Проверяет `m5-stand` |

`gxg_identity` совместим по коду: плагин берёт `user_context`, `metadata["tool"]`, `server_id`, `payload.headers`, а их источники в 1.1.2 те же. Окончательно это подтверждает только стенд. **Если `m5-stand` красный — это блокер, PR не вливать.**

## Какой web UI брать

**0.3.2** (`sha256:1710facdd8394c26dda1e726d3d4898e178c0ae8305ed3623233718139ad31b1`). Это единственный релиз, где `openapi.json` обновлён до API v1.1.2 (PR #259 web UI). Его же закрепляет compose шлюза. Версия 0.2.4 из README шлюза нацелена на API v1.1.0, README web UI («targets v1.1.1») устарел.

## Как развёрнут

- **`gateway-ui`** (`deploy/railway/contextforge-web-ui.Dockerfile`), по образцу `contextforge.Dockerfile`:
  - сборка: закреплённый образ, `entrypoint.sh` и `tailscale`;
  - запуск: стартует root'ом, `chown` volume и переход на uid 1001 через `setpriv` (есть в базовом UBI9);
  - узел `gxg-gateway-ui` с тегом `tag:gateway-ui`, состояние узла на volume;
  - сеть: BFF слушает `127.0.0.1:3001`, `tailscale serve` 443 → loopback;
  - доступ к шлюзу: `CONTEXTFORGE_URL=http://contextforge.railway.internal:4444` по private networking. Правила tailnet к `tag:gateway` не нужны;
  - cookie: `COOKIE_SECURE=true` и `PUBLIC_ORIGIN`, его задаёт владелец.
- **Redis, а не память.** При `COOKIE_SECURE=true` или `NODE_ENV=production` BFF отказывается стартовать с `REDIS_URL=memory://`. Отказ от secure-cookie хуже. Поэтому отдельный сервис `gateway-ui-redis`:
  - `redis:8.8.4-alpine` по digest;
  - пароль генерирует деплой;
  - persistence нет: рестарт разлогинивает операторов, и это приемлемо;
  - только private networking.
- **ACL:** `group:operators` → `tag:gateway-ui:443`, больше ничего. В тестах есть deny для агентов, Signals, approver'ов и для исходящих с самого узла. Это расширение сети: CI-гейт `grants-widening` ждёт метку `widening-approved` от владельца.
- **Старый Admin UI.** `MCPGATEWAY_UI_ENABLED=true` и порт 8443 остаются на переходный период. Когда оператор подтвердит, что web UI покрывает его работу, отдельный PR до 2027-01-20 выключит UI и удалит правило 8443. `MCPGATEWAY_ADMIN_API_ENABLED=true` остаётся: на нём работает BFF.

## Выкатка (оркестратор, после слияния)

1. Снимок `contextforge-db`: `pg_dump -Fc` из Railway. Нужен для отката миграций.
2. ACL из файла — в консоль Tailscale.
3. Владелец создаёт ключ с `tag:gateway-ui` и задаёт `TS_AUTHKEY` и `PUBLIC_ORIGIN` у `gateway-ui`.
4. `railway_deploy.py`, затем `--verify`.
5. Проверка: `/health` шлюза; `pilot_agent.py probe` для pilot, signals и hermes; вход оператора в web UI; Gmail OAuth через `/oauth/callback`.

## Риски

1. **Миграции необратимы без снимка.** Не у всех 11 миграций есть корректный downgrade. Без снимка откат на v1.1.1 рискованный.
2. **Плагины проверены только стендом.** CHANGELOG молчит о `cpex`, а версию `cpex` внутри образа без Docker-демона мы не видели. Защита — `m5-stand` и `PLUGINS_FAIL_ON_PLUGIN_ERROR=true`: при сбое шлюз не стартует, отказ закрытый.
3. **Пароль администратора.** Если оператор сменит пароль платформенного админа в web UI, отзовутся его API-токены и сломается `PLATFORM_ADMIN_PASSWORD` для job'ов `pilot_agent`. Токены агентов не затронуты: они принадлежат пользователям-агентам.
4. **Новый узел и Redis — новая поверхность.** Redis хранит JWT операторов. Он без tailnet, с паролем, но доступен любому сервису проекта Railway по private networking.
5. **Возраст образа Redis.** Дату публикации `redis:8.8.4-alpine` проверить не удалось: реестр ограничил запросы. Перед выкаткой стоит сверить, что образу не меньше двух недель.

## Вопросы владельцу

| Что | Зачем | Почему | По умолчанию |
| --- | --- | --- | --- |
| Поставить `widening-approved` на PR | Без метки CI красный | Новое правило ACL: операторы → `tag:gateway-ui:443` | Ставите после просмотра diff ACL |
| Когда выключать старый Admin UI и 8443 | Убрать вторую админку и лишний порт | Поддержка кончается 2027-01-27 | После того как оператор неделю поработает в web UI, но не позже 2027-01-20 |
| Redis или память для сессий web UI | С памятью BFF требует отключить secure-cookie | Компромисс: безопасность cookie против ещё одного сервиса | Redis без persistence |
| Снимок `contextforge-db` перед выкаткой | Откат миграций v1.1.2 | Не у всех миграций есть downgrade | Да, разовый `pg_dump`, хранится как бэкапы approval-db |
