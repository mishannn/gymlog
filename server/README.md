# Gymlog API (Cloudflare Workers)

Отдельный пакет `server/` — backend для Gymlog: D1, Better Auth, MCP и sync API.
SPA на GitHub Pages остаётся офлайн-first; сервер хранит копию и даёт доступ
MCP-клиентам (Claude, ChatGPT, MCP Inspector).

## Что внутри

- **Cloudflare Workers + Hono** — один Worker, один домен.
- **D1 + Drizzle ORM** — миграции в `migrations/`.
- **Better Auth 1.7** — email/password, роли `admin`/`user`, JWT, OAuth 2.1 для MCP
  (`mcp()`), CIMD, отключённая публичная регистрация.
- **MCP SDK v2** — stateless `/mcp`, только tools, scope `gymlog:read` / `gymlog:write`.
- **Sync API** — полный union тренировок, без версий и conflict UI.
- **Каталог** — 1324 упражнения, 11 групп мышц, 28 снарядов, 10 категорий, 19 целей.

Структура:

```
src/
  index.ts              Hono app и маршруты
  auth.ts               Better Auth instance
  auth-options.ts       плагины и OAuth scopes/resources
  api-auth.ts           проверка Bearer-токена для /api/sync
  db/schema.ts          доменные таблицы
  db/auth-schema.ts     таблицы Better Auth (сгенерированы)
  catalog/              словарь, resolver, сид
  services/             упражнения, тренировки, sync, audit, idempotency
  mcp/                  MCP server и tools
  routes/               admin, pages (login/consent), sync, spa-auth
migrations/             D1 SQL
scripts/                seed, generate-auth
test/                   unit + Miniflare/D1 integration
```

## Локальный запуск

Требуется Node 22+. Пакеты ставятся обычным `npm`, lock-файл — `package-lock.json`.

```bash
cd server
npm install
cp .dev.vars.example .dev.vars

npm exec wrangler d1 create gymlog
# скопируйте database_id из вывода в server/wrangler.jsonc
npm exec wrangler d1 migrations apply gymlog --local
npm seed
npm dev
```

По умолчанию:

- API/MCP: `http://localhost:8787`
- MCP endpoint: `http://localhost:8787/mcp`
- SPA origin: `http://localhost:5173` (Vite dev)
- SPA callback: `http://localhost:5173/oauth/callback`

В `.dev.vars` задайте свои `BETTER_AUTH_SECRET` и `ADMIN_BOOTSTRAP_TOKEN`.

### Проверка

```bash
curl -s http://localhost:8787/health
curl -s http://localhost:8787/.well-known/oauth-protected-resource/mcp
curl -s http://localhost:8787/.well-known/oauth-authorization-server/api/auth
curl -i -X POST http://localhost:8787/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Последний запрос должен вернуть `401` и `WWW-Authenticate` с
`resource_metadata=".../.well-known/oauth-protected-resource/mcp"`.

## Первый админ

```bash
curl -X POST http://localhost:8787/admin/bootstrap \
  -H 'content-type: application/json' \
  -H "X-Bootstrap-Token: $ADMIN_BOOTSTRAP_TOKEN" \
  -d '{"email":"admin@example.com","password":"длинный-пароль","name":"Admin"}'
```

Повторный bootstrap возвращает `409`. Пароль нигде не логируется и не
возвращается.

Дальше создайте пользователя (нужна admin-сессия; cookie из
`/api/auth/sign-in/email`):

```bash
curl -X POST http://localhost:8787/admin/users \
  -H 'content-type: application/json' \
  -b cookies.txt \
  -d '{"email":"user@example.com","password":"длинный-пароль","name":"User"}'
```

## OAuth-клиент для SPA

Публичный клиент без секрета, PKCE обязателен. Создаётся админом:

```bash
curl -X POST http://localhost:8787/admin/oauth-clients \
  -H 'content-type: application/json' \
  -b cookies.txt \
  -d '{
    "clientId":"gymlog-spa",
    "name":"Gymlog SPA",
    "redirectUris":["https://mishannn.github.io/gymlog/oauth/callback"]
  }'
```

Для локальной разработки добавьте в `redirectUris`
`http://localhost:5173/oauth/callback` (или вызовите endpoint повторно —
он обновляет существующего клиента).

## Продакшен

1. Создайте D1 и впишите `database_id` в `wrangler.jsonc`.
2. Задайте стабильные HTTPS URL в `wrangler.jsonc` (или через dashboard):
   - `BETTER_AUTH_URL=https://api.example.com`
   - `MCP_RESOURCE=https://api.example.com/mcp` — ровно, без trailing slash
   - `API_RESOURCE=https://api.example.com/api`
   - `APP_ORIGIN=https://mishannn.github.io`
3. Секреты:
   ```bash
   wrangler secret put BETTER_AUTH_SECRET
   wrangler secret put ADMIN_BOOTSTRAP_TOKEN
   ```
4. Миграции и сид:
   ```bash
   wrangler d1 migrations apply gymlog --remote
   cd server && npm seed:remote
   ```
5. Деплой:
   ```bash
   wrangler deploy
   ```
6. Bootstrap админа, создание пользователя и SPA-клиента — теми же запросами,
   что выше, но с продакшен-URL.

`workers.dev` технически подходит, но OAuth issuer/audience должны быть
стабильными; для реального использования лучше custom domain.

### GitHub Pages

В настройках сборки SPA (Actions → Variables) задайте:

- `VITE_API_URL=https://api.example.com`
- `VITE_OAUTH_CLIENT_ID=gymlog-spa`

`404.html` уже копируется из `index.html` в workflow, поэтому deep link
`/gymlog/oauth/callback` открывает приложение. После логина SPA сама делает
initial sync.

## MCP-клиенты

- URL коннектора: `https://api.example.com/mcp`
- Discovery: `https://api.example.com/.well-known/oauth-protected-resource/mcp`
- Authorization Server: `https://api.example.com/api/auth`
- Scopes: `gymlog:read`, `gymlog:write` (плюс `offline_access` для refresh token)
- MCP Inspector: вставьте `/mcp`, пройдите OAuth, вызовите `get_exercise_facets`.

Подробности и примеры инструментов — [`docs/mcp.md`](./docs/mcp.md).

## Sync

SPA синхронизирует полный `WorkoutBundle` и получает полный union. Сервер не
удаляет данные при sync; удаления — отдельная явная операция. Подробности,
union-правила и ограничения — [`docs/sync.md`](./docs/sync.md).

## Тесты

```bash
cd server
npm typecheck
npm test
```

Тесты запускаются в `@cloudflare/vitest-pool-workers` + Miniflare/D1:
миграции, bootstrap, OAuth discovery, полный PKCE-flow, MCP tools, sync union,
идемпотентность, cross-user изоляция, confirm token и undo.

## Ограничения и решения

- **CIMD на Workers.** Node-транспорт Better Auth пиннит DNS-ответ; Workers
  этого не умеет. Наш `fetchClientMetadataResource` требует HTTPS, запрещает
  credentials/fragments/redirects и приватные hostname. Для максимальной
  защиты можно дополнительно включить `isMetadataDocumentUrlAllowed` с
  allowlist доменов.
- **Opaque vs JWT access token.** Better Auth выпускает JWT только если
  OAuth-запрос содержит `resource` (RFC 8707). SPA и MCP-клиенты обязаны
  передавать `resource=<API_RESOURCE|MCP_RESOURCE>`. Иначе токен opaque и не
  подходит для `requireMcpAuth`/sync middleware.
- **D1 не умеет интерактивные транзакции.** Идемпотентность — через
  `(user_id, request_id)` + `ON CONFLICT`; sync сохраняет коллизии новыми UUID.
- **Нет публичной регистрации, соцлогина, восстановления пароля и рассылок** —
  по условиям задачи.
- **Нет версий/истории sync.** Последняя запись MCP пишется в `mcp_audit` для
  `undo_last_change`; это не event sourcing.
- **SPA удаления.** Синк не удаляет; локальные удаления хранятся в tombstone,
  чтобы union не воскрешал их. Серверное удаление — dashboard/MCP.
- **Кардио в каталоге.** У 28 кардио-упражнений нет одной из 11 мышечных групп;
  resolver даёт им fallback `core`, чтобы колонка `primary_muscle_group_id`
  оставалась NOT NULL, а словарь — ровно 11 групп.

## Скрипты

```bash
npm typecheck
npm test
npm dev
npm deploy
npm db:migrate:local
npm db:migrate:remote
npm seed
npm seed:remote
npm auth:generate   # пересобрать migrations/0001_better_auth.sql
```
