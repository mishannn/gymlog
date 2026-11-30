# MCP tools

Endpoint: `POST https://gymlog-api.bxedi.workers.dev/mcp` (stateless, tools only).
Транспорт — Streamable HTTP; современные клиенты (2026-07-28) и legacy
(2025-era) обслуживаются одним `createMcpHandler`.

Аутентификация — OAuth 2.1 access token в `Authorization: Bearer …`.
Токен обязан быть выпущен для `aud = MCP_RESOURCE` (`https://gymlog-api.bxedi.workers.dev/mcp`).
Без токена — `401` + RFC 9728 `WWW-Authenticate`; при недостаточном scope —
`403 insufficient_scope`.

## Словарь и поиск

### `get_exercise_facets()`

Один вызов возвращает весь словарь из БД:

- `muscle_groups`: 11 групп (`id`, `label_ru`, `label_en`, `hint_ru`,
  `exercise_count`);
- `equipment`: 28 снарядов (`kind`: `free_weight | machine | bodyweight | cardio | other`);
- `categories`: 10 категорий;
- `targets`: 19 целей;
- `usage_hint`.

Счётчики считаются по актуальной БД, включая кастомные упражнения пользователя.
Вызывайте первым, если не знаете id. Не выдумывайте названия групп.

### `list_muscle_groups(include_counts?)`

Только 11 групп. `include_counts=true` добавляет `exercise_count`.

### `list_equipment(kind?)`

Только снаряды, опционально по типу.

### `list_exercise_categories()`

Только 10 категорий.

### `search_exercises(...)`

```
search_exercises({
  query?: string,
  muscle_group?: string,
  equipment?: string,
  category?: string,
  target?: string,
  include_secondary?: boolean,  // по умолчанию только основная группа
  limit?: number                // 1..50, по умолчанию 8
})
```

Фильтры принимают **id или русскую подпись**:

- `muscle_group: "quads"` === `muscle_group: "Квадрицепсы"`
- `equipment: "barbell"` === `equipment: "Штанга"`

`query` нормализуется: lower case, `ё → е`, пунктуация убирается. Ищет по
`name_en`, `name_ru`, алиасам и `search_text`. Ранжирование:
exact name → exact alias → prefix → contains; при равенстве — выше
`usage_count` пользователя. В каждом элементе есть `match:
"exact" | "alias" | "prefix" | "contains"`.

Без `query` и без фильтров возвращается структурированная ошибка
`EMPTY_QUERY` с подсказкой вызвать `get_exercise_facets` — все 1324 записи
не отдаются.

### `get_exercise(exercise_id | name)`

Полная `ExerciseCard`: `ExerciseRef` + `aliases`, `instructions_ru`,
`media_url`, `attribution`, `last_used`, `usage_count`, `pr`, `e1rm`.
Если имя неоднозначно — `AMBIGUOUS_EXERCISE` со списком кандидатов
(каждый — `ExerciseRef`), первый молча не выбирается.

## Чтение тренировок

| Tool | Что возвращает |
| --- | --- |
| `get_context()` | профиль, локальная дата, итоги недели, последняя тренировка с `ExerciseRef` |
| `get_workout(id? | date?)` | тренировка с упражнениями, подходами и `volume` |
| `list_workouts(from?, to?, limit=20)` | сводки, `exercises: ExerciseRef[]` без дублей |
| `get_exercise_history(exercise, limit=10)` | `ExerciseRef`, `stats` (`pr`, `pr_reps`, `e1rm`, `total_*`), `sessions` |
| `get_week_summary(from?, to?)` | объём, подходы, тренировки, разбивка по группам и снарядам |

Все агрегаты считаются на сервере. История отдаёт `ExerciseRef`, а не
инструкции/GIF — для подробностей отдельный `get_exercise`.

### `ExerciseRef`

```json
{
  "id": "ds-0025",
  "name_ru": "Жим штанги лёжа",
  "name_en": "barbell bench press",
  "primary_muscle_group": { "id": "chest", "label_ru": "Грудь" },
  "secondary_muscle_groups": [
    { "id": "triceps", "label_ru": "Трицепс" },
    { "id": "shoulders", "label_ru": "Плечи" }
  ],
  "equipment": { "id": "barbell", "label_ru": "Штанга", "kind": "free_weight" },
  "category": { "id": "chest", "label_ru": "Грудь" },
  "target": { "id": "pectorals", "label_ru": "Грудные" }
}
```

## Запись

Все write-инструменты требуют `request_id`. Повтор с тем же `request_id`
возвращает сохранённый результат с `duplicate: true` и не создаёт дубль.
Вес — кг, `0..500`; повторения — целое, `1..100`.

| Tool | Аргументы |
| --- | --- |
| `log_workout` | `request_id`, `date?`, `note?`, `exercises: [{ exercise, sets: [{ weight, reps }] }]` |
| `append_sets` | `request_id`, `workout_id`, `exercise`, `sets` |
| `update_set` | `request_id`, `set_id`, `weight?`, `reps?` |
| `delete_set` | `request_id`, `set_id` (soft delete) |
| `delete_workout` | `request_id`, `workout_id`, `confirm_token?` |
| `create_custom_exercise` | `request_id`, `name`, `name_ru?`, `muscle_group`, `equipment`, `category?`, `target?`, `instructions?` |
| `set_profile` | `request_id`, `experience?`, `mode?`, `days_per_week?`, `focus_groups?`, `timezone?` |
| `undo_last_change` | `request_id` |

Ответы write-инструментов содержат `ExerciseRef` затронутых упражнений.

### `delete_workout` — два шага

1. Без `confirm_token` — preview и одноразовый токен на 5 минут:
   ```json
   { "ok": true, "requires_confirmation": true, "preview": { … },
     "confirm_token": "…", "expires_at": 1796076800000 }
   ```
2. С токеном — soft delete:
   ```json
   { "ok": true, "requires_confirmation": false,
     "deleted_workout_id": "…", "deleted_at": 1796076500000 }
   ```

`undo_last_change` откатывает последнюю запись MCP (включая delete) по
`mcp_audit` before/after.

### Даты и таймзона

Дата тренировки — локальная дата пользователя из `user_profiles.timezone`.
Если `date` не передан, сервер берёт «сегодня» в этой таймзоне и всегда
возвращает `resolved_date` / `date`.

## Ошибки

Ошибки структурированы, raw exception не отдаётся:

```json
{
  "ok": false,
  "error": { "code": "AMBIGUOUS_EXERCISE", "message": "…", "hint": "…" },
  "candidates": [ { "id": "ds-0025", "name_ru": "…", "primary_muscle_group": { … } } ]
}
```

Коды: `INVALID_INPUT`, `NOT_FOUND`, `AMBIGUOUS_EXERCISE`, `EMPTY_QUERY`,
`WORKOUT_NOT_FOUND`, `SET_NOT_FOUND`, `CONFIRM_REQUIRED`, `CONFIRM_EXPIRED`,
`CONFIRM_INVALID`, `DUPLICATE_REQUEST_MISMATCH`, `DUPLICATE_REQUEST_IN_PROGRESS`, `UNKNOWN_FACET`, `INTERNAL`.

## Пример вызова (JSON-RPC)

```bash
curl -X POST https://gymlog-api.bxedi.workers.dev/mcp \
  -H "Authorization: Bearer $MCP_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{
    "jsonrpc":"2.0","id":1,"method":"tools/call",
    "params":{"name":"search_exercises","arguments":{
      "muscle_group":"Квадрицепсы","equipment":"Штанга","limit":3
    }}
  }'
```

## Подключение

- **MCP Inspector**: URL `https://gymlog-api.bxedi.workers.dev/mcp`, OAuth discovery
  автоматически, scope `gymlog:read`/`gymlog:write`.
- **Claude / ChatGPT**: custom connector с URL `/mcp`. Логин и consent
  открываются на Worker (`/sign-in`, `/consent`); аккаунт создаёт админ.
- **OpenCode**: `opencode mcp add gymlog --global --url https://gymlog-api.bxedi.workers.dev/mcp`,
  затем `/mcps` → `gymlog` → Sign in.
- CIMD включён: клиенты с loopback-callback представляются metadata-документом.
  Для клиентов с фиксированным публичным callback (хостинговый OpenCode) включён
  RFC 7591 DCR — регистрация проходит без сессии, но токен всё равно выдаётся
  только после логина и согласия на `/consent`. Публичная регистрация
  пользователей по-прежнему запрещена.
