# Общая страница настройки коннекторов: спека и оценка

**Статус:** проект, не принято. Кода нет. Ветка `claude/connector-setup-ui-spec` от `origin/main`, 2026-12-02.

**Задача (решение владельца 2026-12-01/02).** «К каждому коннектору пилить внутри хаба кастомную UI — нельзя». Шаги настройки описывает сам коннектор через свой служебный API. Hub рисует их на одной общей странице `/operator/connectors/<connector>`. В Hub остаются вход оператора (OIDC), доступ только из tailnet (SEC-26), аудит, CSRF и подпись запросов service JWT. Мастер Telegram — первый пример.

## Коротко

1. Новый контракт `gxg-connector-setup/v1`: два метода у коннектора — `GET /internal/v1/setup` (что показать) и `POST /internal/v1/setup/{step}` (что ввёл оператор). Ответ — один текущий шаг: заголовок, текст, поля из пяти типов, кнопки, статус, ошибка.
2. В Hub — один общий маршрут и один шаблон вместо `/operator/telegram`. Типы полей Hub знает заранее, логику шагов — нет.
3. Telegram-сервис получает адаптер на ~150 строк поверх своей машины состояний входа; старые `/internal/v1/admin/tg-pilot/*` остаются на переходный период (их читает `scripts/deploy/pilot_agent.py`).
4. Разметка upstream-инструментов (MCC-12) ложится в тот же формат: один инструмент — один шаг с двумя выборами. Но результат такого шага — черновик для PR, а не запись: смена разметки остаётся расширением прав через Git и `widening-approved`.
5. Объём: 3 PR, ~900 строк вместе с тестами, из них Hub ~500, Telegram-сервис ~350.

## Как устроено сейчас

**Hub (`approval/ui`).**

| Часть | Где | Что делает |
| --- | --- | --- |
| Маршруты | `app.py:650–676` | `GET /operator/telegram` рисует состояние; `POST /operator/telegram/{step}` для `phone`, `code`, `password`, `cancel`, `scope`; затем 303 (PRG) |
| Состояние экрана | `app.py:592` `wizard_view` | `GET status` → если `authorized`, ещё `GET scope` и `GET chats`; иначе `login` ∈ `code_sent`, `password_required`, иначе `idle`; нет ответа → `down` |
| Логика шагов | `app.py:621` `wizard_step` | Проверки формата (телефон `^\+?\d{7,15}$`, код `^\d{3,8}$`, пароль ≤ 256, ≤ 3 чатов, чат из `GET chats`) и вызов API |
| Клиент | `tgadmin.py` (~110 строк) | Service JWT `iss=approval-ui`, `aud=telegram`, ≤ 60 с, ключ `GXG_UI_SVC_KEY`; заголовок `X-GxG-Operator`; база `/internal/v1/admin/tg-pilot/`; тексты ошибок по статусу 400/401/403/404/409/429; сообщение ≤ 200 символов |
| Шаблон | `operator_telegram.html` | Четыре ветки по состоянию, свой текст на каждую |
| Константы | `app.py:70–80` | Тексты ошибок, `TG_SCOPE_MAX = 3`, регулярки |
| Тесты | `tests/test_telegram_wizard.py` | Фейк admin API с той же проверкой JWT: весь мастер, 2FA, CSRF, 404 не-оператору, секреты не в HTML и не в логах |
| Деплой | `deploy/railway/services.yaml:287,296,348` | `GXG_TELEGRAM_ADMIN_URL` (private, `:8082`), секрет `GXG_UI_SVC_KEY` только у `ui`, `TELEGRAM_ADMIN_CALLER_KEYS` у `telegram` |

**Admin API Telegram-сервиса** (по фейку в тестах Hub и `tgadmin.py`; сам репозиторий `gxg-telegram-service` в этой сессии прочитать не дали — сверить при PR 2):

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `status` | — | `{authorized, login: idle\|code_sent\|password_required, sync}` |
| POST | `login/start` | `{phone}` | `{login: code_sent}` |
| POST | `login/code` | `{code}` | `{login: password_required}` или `{authorized: true}`; неверный код — 400 `{message}` |
| POST | `login/password` | `{password}` | `{authorized: true}` |
| POST | `login/cancel` | — | `{}` |
| GET | `chats` | — | `[{chat_ref, title, kind}]` |
| GET/PUT | `scope` | `{chat_refs: [...]}` | `{chat_refs}` (или голый список) |

Ошибки: 400 (неверный ввод), 401 (подпись), 403, 404 (нет подключения), 409 (шаг не совпал с состоянием), 429 (flood-wait), 5xx, нет ответа.

**Где это в спеках.** MCC (`mcp-connector-contract-v1.md`) про служебный API настройки не говорит ничего. В `approval-service-v1.md` экрана оператора в таблице «Web UI» нет; есть AS-06 (service JWT), AS-15 (cookie, CSP без inline-скриптов), AS-28/AS-29 (`ui` ходит только в БД и IdP — мастер это уже нарушает, см. риски), SEC-26 (`ui` только из tailnet). ADR-0004 заменён ADR-0005: сессией Telegram владеет сам сервис; об admin API там ни слова. Мастер описан только в отчёте `reports/M13-UI-TELEGRAM.md`.

**Что здесь специфично для Telegram** и должно уйти из Hub: пути API, имена шагов, регулярки, тексты, предел 3 чата, разбор `status`/`chats`/`scope`, шаблон. **Что общее** и остаётся: проверка оператора, CSRF, PRG, подпись JWT, вырезание введённого из текстов ошибок, отсутствие логов тел, `down`-экран.

## Контракт шагов `gxg-connector-setup/v1`

### Методы коннектора

Служебный порт коннектора (у Telegram — `:8082`), только private network. Каждый запрос — service JWT (`iss=approval-ui`, `aud=<connector id>`, AS-06) и `X-GxG-Operator: oidc:<iss>:<sub>`. Без валидного JWT — 401, без оператора — 400.

| Метод | Путь | Тело | Ответ |
| --- | --- | --- | --- |
| GET | `/internal/v1/setup` | — (query `q` и `field` — поиск в списке, см. ниже) | `200` Setup-view |
| POST | `/internal/v1/setup/{step}` | `{"action": "<id>", "values": {"<name>": "<str>" \| ["<str>", ...]}, "rev": "<rev>"}` | `200` Setup-view (следующий шаг) или `4xx` Setup-error |

Коннектор хранит состояние сам. Hub между запросами ничего о шаге не помнит.

### Setup-view

```json
{
  "contract": "gxg-connector-setup/v1",
  "title": "Подключение Telegram",
  "status": { "state": "needs_input", "text": "Аккаунт не подключён" },
  "step": {
    "id": "login.code",
    "rev": "s7",
    "title": "Код из Telegram",
    "text": "Код пришёл в приложение Telegram.",
    "progress": { "n": 2, "of": 3 },
    "fields": [
      { "name": "code", "type": "secret", "label": "Код", "required": true,
        "inputmode": "numeric", "pattern": "^\\d{3,8}$", "max_len": 8 }
    ],
    "actions": [
      { "id": "submit", "label": "Войти", "primary": true },
      { "id": "cancel", "label": "Начать заново", "skip_validation": true }
    ]
  },
  "summary": [ { "label": "Синхронизация", "value": "idle" } ]
}
```

- `status.state`: `needs_input` (есть шаг с полями), `working` (коннектор занят; страница предлагает «Обновить»), `done` (настройка завершена; `step` MAY быть — например, изменить выбор чатов), `blocked` (дальше нельзя без вмешательства; `text` объясняет).
- `step.rev` — версия шага у коннектора. Hub возвращает её в `POST`; устаревшая → коннектор отвечает 409 `stale_step`, Hub перерисовывает текущий шаг. Это вместо нынешнего «409: шаг не совпадает».
- `summary` — до 10 пар «подпись — значение» только для показа (статус синхронизации, выбранные чаты).
- `actions` — 1–4 кнопки. `skip_validation` — кнопка без проверки полей (отмена, назад).

### Типы полей (весь набор)

| `type` | HTML | Значение | Атрибуты |
| --- | --- | --- | --- |
| `text` | `<input>` | строка | `label`, `hint`, `required`, `max_len` (≤ 1024), `pattern` (только подсказка браузеру), `inputmode` (`text`/`numeric`/`tel`/`email`), `placeholder` |
| `secret` | `<input type=password autocomplete=off>` | строка | то же, что `text` |
| `select` | радиокнопки | одна строка из `options[].value` | `options` (≤ 200), `searchable`, `options_total` |
| `multiselect` | чекбоксы | список строк из `options[].value` | `options` (≤ 200), `searchable`, `options_total`, `min`, `max` |
| `confirm` | один чекбокс | `"yes"` | `label` (текст того, с чем человек соглашается) |

`options[]`: `{value, label, hint?, selected?}`. Неизвестный `type` или `contract` — Hub не рисует форму и пишет «Hub не умеет показать этот шаг, обновите Hub» (никакой отправки «наугад»).

**Поиск в списке без JavaScript** (AS-15 запрещает inline-скрипты). У `searchable` поля Hub рисует отдельную GET-форму «Найти». Hub передаёт `q` (≤ 100 символов) и `field` в `GET /internal/v1/setup`, коннектор фильтрует сам и возвращает до 200 вариантов; уже выбранные (`selected: true`) коннектор MUST вернуть всегда. `options_total` — сколько всего, чтобы Hub написал «показано 200 из 1 340, уточните поиск».

### Setup-error

`{"code": "<код MCC>", "message": "<текст для человека, ≤ 200>", "field": "<name>?"}` — коды из словаря MCC-05 (`invalid_argument`, `rate_limited`, `conflict`, `not_found`, `permission_denied`, `temporarily_unavailable`) плюс `stale_step`. `field` — Hub показывает текст рядом с полем. На 4xx Hub перерисовывает текущий шаг (новый `GET`) с этим текстом.

### Секреты и любые введённые значения

Hub обращается со **всеми** введёнными значениями одинаково, а не только с `secret` (телефон — тоже персональные данные):

1. Значение уходит в коннектор один раз, в теле `POST`. В Hub не логируется, не пишется в БД и аудит, не кладётся в сессию и cookie.
2. Ответ на `POST` — всегда 303 на `GET` (PRG). Введённое не попадает обратно в HTML: `value` у полей пустой. Исключение — `select`/`multiselect`: отмеченное берётся из `selected` ответа коннектора, а не из формы.
3. Из текста ошибки коннектора Hub вырезает каждое введённое значение (как сейчас `api_error(..., *hidden)`).
4. `secret` отличается только видом поля (маска). Коннектор MUST NOT возвращать значение `secret` ни в каком ответе и MUST NOT логировать его.

### Проверки в Hub и в коннекторе

- **Hub (общие, до вызова):** CSRF; оператор; `step` и `action` есть в текущем шаге; `required`; длина ≤ `max_len` и ≤ 1024; `select`/`multiselect` — каждое значение из `options` текущего ответа (как сейчас «чат из `GET chats`»); `min`/`max`. Регулярку `pattern` Hub не выполняет (это код коннектора; только атрибут для браузера).
- **Коннектор (окончательные):** формат (`^\+?\d{7,15}$` и т. п.), смысл, предел 3 чата. Hub — удобство, коннектор — граница.

### Где Hub берёт список коннекторов

Переменная `ui`: `GXG_CONNECTOR_SETUP="telegram=http://${{telegram.RAILWAY_PRIVATE_DOMAIN}}:8082"` (через запятую; каждый URL — в `internal_urls`, `--verify` требует `*.railway.internal`). `aud` = ID коннектора. Заменяет `GXG_TELEGRAM_ADMIN_URL` и `GXG_TELEGRAM_ADMIN_AUDIENCE`. Ключ тот же — `GXG_UI_SVC_KEY`. На стороне коннектора — `<X>_ADMIN_CALLER_KEYS` (как `TELEGRAM_ADMIN_CALLER_KEYS`). Альтернатива — поле в реестре платформы (вопрос Q2).

### Аудит

На каждый `POST` Hub пишет в `audit_events` (`gxg_ui` имеет `INSERT`, AS-27): `actor` = оператор, `kind = connector_setup`, `connector`, `step`, `action`, **имена** полей, итог (`ok` / код ошибки / `unavailable`). Значений нет. Коннектор ведёт свой аудит с `X-GxG-Operator` (MCC-08).

### Разметка upstream-инструментов (MCC-12) — дорога открыта

У upstream MCP-сервера нет нашего кода, служебного API тоже нет. Поэтому шаги для `kind: upstream_mcp` в будущем отдаёт встроенный провайдер Hub в том же формате `gxg-connector-setup/v1` (in-process, без HTTP). Формат это выдерживает без новых типов:

- «Список инструментов сервера» — шаг-обзор: `summary` и `select` «какой разметить».
- «Разметить инструмент» — шаг на инструмент: `select` «класс эффекта» (`read`, `external_effect`, `high_risk`), `select` «где в аргументах ресурс» (варианты — JSON-пути из `inputSchema`), `multiselect` «запрещённые аргументы», `confirm`.
- **Итог — черновик, а не запись.** Смена разметки — расширение прав (GR-28, `widening-approved` вручную у владельца). Поэтому последний шаг показывает готовый YAML и путь `connectors/<id>/gxg-manifest.yaml`; применяется он только через PR. Для этого в контракте зарезервирован блок показа `step.output: {format: "yaml", text}` — только вывод, ввод через него невозможен. В v1 Hub его рисует как `<pre>`; Telegram его не использует.

Что формат намеренно не делает: таблицы с редактированием по строкам, вложенные группы, условные поля внутри шага. Если понадобятся — `contract: gxg-connector-setup/v2`; старый Hub на v2 покажет «обновите Hub», а не сломанную форму.

## Что меняется

### Hub (`approval/ui`)

| Было | Станет |
| --- | --- |
| `tgadmin.py` (`TelegramAdmin`, путь `/internal/v1/admin/tg-pilot/`) | `setup.py`: `SetupClient(connector, base_url, key)` — тот же код подписи и разбора ошибок, путь `/internal/v1/setup`; тексты по статусу без слова «Telegram». ~120 строк |
| `wizard_view`, `wizard_step`, константы Telegram в `app.py` | Общие `setup_view`, `setup_step`: проверки из раздела выше. ~120 строк |
| `/operator/telegram`, `/operator/telegram/{step}` | `/operator/connectors` (список с `status.text`), `/operator/connectors/{connector}`, `POST /operator/connectors/{connector}/{step}`. Старый `/operator/telegram` — 301 на новый адрес (один релиз), потом удалить |
| `operator_telegram.html` | `operator_connector.html`: цикл по `fields`, пять типов, `summary`, `output`, кнопки. ~80 строк |
| `Deps.telegram_admin` | `Deps.connector_setup: Mapping[str, SetupClient]` |
| `cli.py`: `GXG_TELEGRAM_ADMIN_URL`, `..._AUDIENCE` | `GXG_CONNECTOR_SETUP` |
| `services.yaml`, `railway_deploy.py --verify` | Переименование переменной, проверка «каждый URL приватный»; `caller_keys` без изменений |
| `list.html`, `base.html` | Ссылка «Коннекторы» вместо «Подключение Telegram» |
| `scripts/deploy/pilot_agent.py` | Читает `scope`/`chats` через старый admin API Telegram — оставить как есть до PR 3 |
| — | Аудит `connector_setup` в `audit_events` |

### Telegram-сервис (`gxg-telegram-service`)

- Новый модуль `setup` на порту `:8082`: `GET /internal/v1/setup`, `POST /internal/v1/setup/{step}` поверх существующей машины состояний. Шаги: `login.phone` (`text`, `inputmode: tel`), `login.code` (`secret`, `numeric`), `login.password` (`secret`), `scope` (`multiselect`, `searchable`, `max: 3`, варианты — чаты аккаунта); `cancel` — action на шагах входа. `summary` — синхронизация и выбранные чаты. Тексты, регулярки и предел 3 переезжают сюда из Hub.
- Поиск чатов по `q` на стороне сервиса (сейчас Hub получает весь список).
- `rev` шага (счётчик переходов) и ответ 409 `stale_step`.
- JWT: `aud=telegram`, вызывающий `approval-ui` — без изменений.
- Старые `/internal/v1/admin/tg-pilot/*` живут до PR 3.
- Contract-тест: ответы проходят JSON Schema `connector-setup.schema.json` из Hub.

### Спеки

- `mcp-connector-contract-v1.md`: **MCC-13** — служебный API настройки (проект в этой ветке).
- `approval-service-v1.md`: строка «Настройка коннекторов» в таблице Web UI и **AS-36** (проект в этой ветке); оговорка к AS-29 про исходящие `ui` → служебные порты коннекторов.
- `schemas/connector-setup.schema.json` — в PR 1, не сейчас.

## Объём работ по PR

| PR | Репозиторий | Что | Строк (код / тесты) |
| --- | --- | --- | --- |
| 1 | GxG-hub | Схема `connector-setup.schema.json`; `setup.py`, общие маршруты, шаблон, аудит, `GXG_CONNECTOR_SETUP`, деплой и `--verify`; фейк-коннектор в тестах по схеме (переписать `test_telegram_wizard.py` в `test_connector_setup.py`: те же проверки — CSRF, 404 не-оператору, секреты не в HTML и логах, ошибки, PRG, поиск, неизвестный тип). Старый мастер пока не удаляется | ~330 / ~250 |
| 2 | gxg-telegram-service | Модуль `setup`, поиск чатов, `rev`, contract-тест по схеме Hub | ~200 / ~150 |
| 3 | GxG-hub | Удалить `tgadmin.py`, `/operator/telegram`, `operator_telegram.html`, константы; 301-редирект; `pilot_agent.py` читает выбор через `GET /internal/v1/setup` (`summary`) или остаётся на старом API, если Telegram его оставит | −250 / ~40 |

Порядок: 1 → 2 → проверка на стенде против фейка и реального сервиса без живого Telegram → 3. Живой вход в Telegram — отдельная проверка владельцем после деплоя.

## Риски

| # | Риск | Что делаем |
| --- | --- | --- |
| 1 | **Коннектор решает, что показать оператору.** Скомпрометированный коннектор может нарисовать «введите пароль от Google» и собрать чужой секрет через страницу Hub | Страница всегда пишет крупно, от чьего имени шаг: «Шаг задаёт коннектор `telegram`»; список коннекторов задаёт только конфигурация `ui`; новые коннекторы попадают туда через PR. Полностью риск не снимается — это цена «без кода в Hub» |
| 2 | **Шаг может расширить доступ** (выбор чатов — это scope). Hub не знает, какой шаг расширяет | Как сейчас: только оператор в сессии + аудит в Hub и в коннекторе. Вариант строже — вопрос Q3 |
| 3 | **Секрет утечёт через общий код** — новый тип поля, лог ошибки, исключение с телом | Правило «любое введённое = секрет» (не только `secret`); тест на весь мастер с `caplog` DEBUG, как сейчас; коннектор MUST NOT возвращать значения |
| 4 | **AS-29 уже нарушен:** `ui` по спеке ходит только в БД и IdP, а мастер ходит в Telegram-сервис. Общая страница делает это нормой для всех коннекторов | AS-36 явно разрешает `ui` → служебные порты коннекторов из `GXG_CONNECTOR_SETUP`, только private network |
| 5 | **Нет доступа к коду `gxg-telegram-service`** в этой сессии: admin API описан по фейку Hub | Сверить в PR 2; расхождения — правка этой спеки до кода |
| 6 | **Сломать работающий мастер пилота** при переходе | PR 1 добавляет новое рядом, старое удаляется только в PR 3 после проверки |
| 7 | **Большие списки** (сотни чатов) без JavaScript | Поиск на стороне коннектора, ≤ 200 вариантов, выбранные всегда в ответе |

## Вопросы владельцу

| # | Что | Зачем | Почему (вариант по умолчанию) |
| --- | --- | --- | --- |
| Q1 | **Все введённые значения считать секретом, а не только поля `secret`.** По умолчанию: да | Телефон, e-mail, логин — тоже персональные данные; одно правило проще проверить тестом | Так работает сейчас (телефон вырезается из ошибок). Разделение «секрет / не секрет» — место для ошибки |
| Q2 | **Где Hub берёт адреса коннекторов.** По умолчанию: переменная `GXG_CONNECTOR_SETUP` у `ui` | Определяет, кто добавляет коннектор на страницу | Так сейчас устроен `GXG_TELEGRAM_ADMIN_URL`, проверка `--verify` уже есть. Поле в подписанном реестре платформы надёжнее, но требует правки схемы реестра и bundle — можно позже |
| Q3 | **Шаг, расширяющий доступ (выбор чатов), — без дополнительного подтверждения.** По умолчанию: да, как сейчас (сессия оператора + аудит) | Сужение/расширение доступа у вас обычно с кнопкой или `widening-approved` | Пилот: один оператор, ≤ 3 чата. Строже — коннектор помечает шаг `widens: true`, Hub требует passkey (AS-30). Это +1 день, можно добавить без смены формата |
| Q4 | **Разметку upstream-инструментов страница только готовит черновиком YAML, применять — через PR.** По умолчанию: да | Иначе страница стала бы вторым путём расширения прав мимо `widening-approved` | Решение Q6 из `universal-approval.md`: разметка живёт в Git |
| Q5 | **Старый `/operator/telegram` — один релиз редирект, потом удалить.** По умолчанию: да | Закладки и `pilot_agent.py` | Держать два мастера дольше — двойная поддержка |
