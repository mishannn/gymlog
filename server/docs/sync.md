# Sync protocol

Sync — full-state union между SPA (Dexie/IndexedDB) и D1. Никаких версий,
курсоров, `since`, conflict-resolution UI и промежуточных conflict-таблиц.
Задача sync — **не потерять данные**.

## Аутентификация

SPA — публичный OAuth-клиент `gymlog-spa` (PKCE, без client secret).

1. SPA открывает
   `https://gymlog-api.bxedi.workers.dev/api/auth/oauth2/authorize` с параметрами
   `client_id`, `redirect_uri`, `response_type=code`, `state`,
   `code_challenge`, `code_challenge_method=S256`,
   `scope=gymlog:read gymlog:write offline_access` и **`resource=<API_RESOURCE>`**.
   Без `resource` Better Auth выпускает opaque token, который не принимается
   sync API.
2. Callback: `https://mishannn.github.io/gymlog/oauth/callback` (dev:
   `http://localhost:5173/oauth/callback`) обменивает `code` + `code_verifier`
   через `POST /api/auth/spa/exchange`. Это делает Worker, чтобы не зависеть
   от CORS token endpoint.
3. Access token живёт в памяти вкладки (JWT, ~1 час). Refresh token —
   в IndexedDB (`db.settings`, ключ `sync.auth`), авто-refresh через
   `POST /api/auth/spa/refresh`.
4. Sync-запросы: `Authorization: Bearer <access token>`, `credentials: omit`,
   без cookies. Audience должна быть `API_RESOURCE` (`https://gymlog-api.bxedi.workers.dev/api`);
   MCP-токен для sync не подходит.

## API

### `GET /api/sync`

Полная выгрузка всех тренировок и кастомных упражнений пользователя, включая
soft-deleted (`deletedAt` / `deleted_at`), чтобы SPA мог скрывать удалённое.

### `POST /api/sync`

```json
{
  "workouts": [WorkoutBundle],
  "customExercises": [Exercise]
}
```

Ответ — `{ workouts, customExercises, syncedAt }`, полный union всех
тренировок и custom-упражнений пользователя. В каждом элементе тренировки
есть `ExerciseRef` с `primary_muscle_group`, `secondary_muscle_groups`,
`equipment`, `category`, `target`.

### `WorkoutBundle`

```json
{
  "workout": {
    "id": "uuid",
    "date": "2026-11-30",
    "startTime": "18:30",
    "endTime": "19:45",
    "note": "тяжёлый день",
    "createdAt": 1796076000000,
    "updatedAt": 1796076000000
  },
  "exercises": [
    {
      "id": "uuid-entry",
      "exerciseId": "ds-0025",
      "position": 1,
      "sets": [
        {
          "id": "uuid-set",
          "position": 1,
          "weight": 80,
          "reps": 5,
          "createdAt": 1796076000000,
          "updatedAt": 1796076000000
        }
      ]
    }
  ]
}
```

`id` упражнения в тренировке (`uuid-entry`) необязателен во входе; сервер
сохраняет client-generated id, если он свободен. `id` подхода обязателен.

## Union-правила

Для каждой входящей тренировки:

1. **Новый `workout.id`** → insert.
2. **Существующий `workout.id`** → объединение, коллекции не теряются:
   - `workout_exercises` — по `exerciseId`. Новое упражнение добавляется,
     существующее остаётся.
   - `sets` — по `set.id`:
     - новый id → insert;
     - тот же id в той же тренировке и упражнении → это **правка**: если
       входящий `updatedAt` не старше серверного, подход обновляется на месте
       (weight/reps/position), дубль не создаётся; если старше — серверное
       значение сохраняется;
     - id занят подходом другой тренировки/пользователя → входящий подход
       получает детерминированный UUID, обе записи сохраняются.
   - `note`: если обе непустые и разные — конкатенация
     `server\n\n---\n\nclient`; если одна пустая — непустая; если одна уже
     содержит другую — длинная.
   - `date` / `start_time` / `end_time`: last-writer-wins по
     `workout.updatedAt` — более новая правка клиента применяется, в том числе
     очистка времени (`null`). Если `updatedAt` не передан, входящие значения
     применяются как явное намерение.
3. **Custom exercise**:
   - новый id → insert;
   - существующий id и то же имя, тот же владелец → если входящий `updatedAt`
     новее, обновляются поля (название, инструкции, медиа, `isActive`,
     классификация, алиасы, вторичные мышцы);
   - существующий id и другое имя → сохраняем обе версии, новой присваивается
     детерминированный UUID; входящие ссылки на старый id перенаправляются на
     новую версию.
4. **Чужой `workout.id`** → весь запрос отклоняется с `409`
   (`WORKOUT_ID_CONFLICT`), ничего не записывается. Это защита от импорта
   дневника другого пользователя.
5. **Идемпотентность**: повторный push тех же id/значений не меняет число
   тренировок, упражнений и подходов.

## Удаления

- Sync **никогда не удаляет строки физически**.
- Тренировки: серверное удаление — отдельная явная операция (MCP
  `delete_workout` или dashboard), только soft delete `deleted_at`.
  `GET`/`POST /api/sync` отдают `deleted_at`, SPA удаляет такую тренировку
  локально.
- Подходы: локальное удаление остаётся локальным, набор id хранится в
  tombstone'ах браузера и фильтрует ответ union.
- Свои упражнения: при удалении SPA отправляет `deletedExerciseIds`; сервер
  ставит `is_active = 0` (soft hide), строку не удаляет, чтобы не оставить
  висячие ссылки из тренировок на других устройствах. Локальный tombstone
  (`sync.tombstones.exercises`) не даёт union вернуть упражнение на устройстве,
  где его удалили.
- Tombstone'ы живут в браузере (`db.settings`, ключ `sync.tombstones`): если
  стереть IndexedDB, локальные удаления потеряются, серверные данные останутся.

## Поведение SPA

- В Dexie хранится маркер владельца `sync.ownerId`. Данные можно отправлять
  только в тот аккаунт, который их создал. Если в браузере вошёл другой
  пользователь, sync останавливается со статусом `conflict` и предлагает
  скачать локальные данные в CSV или заменить их данными аккаунта (сначала
  скачивается ответ сервера, поэтому офлайн-ошибка не стирает данные).
- После первого логина — initial sync: отправляются все локальные bundle'ы и
  custom-упражнения. Сервер возвращает полный union; клиент **заменяет**
  локальные записи, которые не менялись с момента начала запроса. Изменённые
  во время запроса остаются в Dexie и уходят следующим push.
- Дальше отправляются только изменённые bundle'ы (по `updatedAt` + dirty set).
  Сервер всё равно возвращает полный union, клиент применяет его к неизменённым
  записям.
- Пока идёт push, новый не начинается. Изменения во время запроса остаются
  локально — это единственная блокировка.
- Debounced push через 3 секунды после изменений; push на `online`, `focus`,
  `visibilitychange`; best-effort `fetch(..., { keepalive: true })` на
  `pagehide` (с той же проверкой владельца).
- Статус: `signed-out` / `syncing` / `synced` / `offline` / `error` /
  `conflict`. В настройках есть кнопка «Синхронизировать» и выход.
- Ошибка сети — retry с backoff; данные остаются в Dexie.
- `VITE_SYNC_ENABLED` можно использовать локально; в проде sync включён, но
  требует `VITE_API_URL` (иначе UI честно пишет «не настроена»).

## Ограничения

- Full-state sync: объём личного дневника небольшой; дельты не нужны.
- Нет версий, истории изменений, diff, event sourcing.
- Нет merge по полям custom-упражнений: при одинаковом id и разных именах
  сохраняются две версии, а не объединяются поля.
- D1 не поддерживает интерактивные транзакции; запись идёт чанками/батчами,
  идемпотентность держится на уникальных ключах.
- Конкурентная правка одного и того же подхода на двух устройствах решается
  last-writer-wins по `updatedAt`; конфликтного UI нет.
- Refresh-токен SPA лежит в IndexedDB. На GitHub Pages все project pages
  аккаунта делят один origin, поэтому XSS в любом другом проекте этого
  аккаунта может прочитать токен. Полное лечение — отдельный домен для SPA;
  промежуточно — короткий TTL и аккуратные сторонние скрипты.
- `removeExerciseFromWorkout` удаляет подходы локально; серверное упражнение
  в тренировке может вернуться пустым (sync не удаляет entries). Это
  осознанный компромисс ради сохранности данных.

## Как проверить

### Curl (нужен API-токен)

```bash
# получить токен SPA-клиентом через OAuth (resource=API_RESOURCE)
curl -s https://gymlog-api.bxedi.workers.dev/api/sync \
  -H "Authorization: Bearer $API_TOKEN"

curl -s -X POST https://gymlog-api.bxedi.workers.dev/api/sync \
  -H "Authorization: Bearer $API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"workouts":[],"customExercises":[]}'
```

Проверьте, что повторный POST с теми же данными не меняет количество
тренировок/подходов.

### SPA на GH Pages

1. Задайте `VITE_API_URL` и `VITE_OAUTH_CLIENT_ID` в build env.
2. Войдите через «Настройки → Синхронизация».
3. Создайте тренировку, отключите сеть, измените подход, включите сеть.
4. Дождитесь `synced`; проверьте тренировку через MCP (`get_workout`).
5. Повторите sync — дублей быть не должно.
6. Удалите тренировку локально, сделайте sync — она не должна вернуться.

### Тесты

`server/test/integration.test.ts` покрывает:

- union одинаковых workout id с разными наборами подходов;
- set collision с разными `weight`/`reps` (оба сохранены, входящий получил
  новый id);
- конкатенацию заметок и повторный push;
- full-state идемпотентность;
- изоляцию пользователей;
- custom exercise с тем же id и другим именем.
