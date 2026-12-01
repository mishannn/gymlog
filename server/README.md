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

npm exec wrangler d1 migrations apply gymlog --local
npm run seed
npm run dev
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

Развёрнуто и работает:

- Worker: `https://gymlog-api.bxedi.workers.dev`
- MCP: `https://gymlog-api.bxedi.workers.dev/mcp`
- Sync API: `https://gymlog-api.bxedi.workers.dev/api/sync`
- OAuth issuer: `https://gymlog-api.bxedi.workers.dev/api/auth`
- D1: `gymlog`, id `ac601885-b36f-4174-adfd-69f7c284126f`
- SPA: `https://mishannn.github.io/gymlog/`

Конфигурация продакшена лежит в `server/wrangler.jsonc` (`database_id` и
`vars`). Локальный `npm run dev` берёт значения из `.dev.vars`, которые
перекрывают `vars`.

### Обновление

```bash
cd server
npm install
npm run db:migrate:remote
npx wrangler deploy
```

Предсозданные OAuth-клиенты (`gymlog-spa`, `gymlog-agent`) лежат в
`provision/clients.sql` — шаг «Provision OAuth clients» применяет файл после
миграций. Клиентов, которым нужен фиксированный публичный callback, добавляйте
туда; CIMD-клиентам ничего не нужно. Файл продакшен-специфичный: локально
клиентов создавайте через `POST /admin/oauth-clients`, иначе они будут
привязаны к прод-ресурсам. Отзыв клиента — `disabled = 1` (через админку или в
файле), потому что деплой перезаписывает `redirectUris` и `scopes`.

Сид каталога нужен только при изменении набора упражнений:

```bash
cd server && npm run seed:remote
```

Секреты живут только в Worker и задаются так:

```bash
npx wrangler secret put BETTER_AUTH_SECRET
npx wrangler secret put ADMIN_BOOTSTRAP_TOKEN
```

### Деплой из GitHub Actions

`.github/workflows/deploy-api.yml` срабатывает на push в `main`, если менялся
`server/`: typecheck → тесты → миграции D1 → `wrangler deploy`. Каталог
перезаливается только вручную: Actions → «Deploy API to Cloudflare» → Run
workflow → `seed=true`.

В настройках репозитория должны быть:

- secret `CLOUDFLARE_API_TOKEN` — токен с правами `Workers Scripts: Edit` и
  `D1: Edit`;
- variable `CLOUDFLARE_ACCOUNT_ID` — id аккаунта Cloudflare.

### Пользователи

Публичной регистрации нет. Первого пользователя (роль `admin`) создаёт
bootstrap; после этого endpoint отвечает `409`, а новых пользователей админ
заводит через `/admin/users`:

```bash
# 1. Сессия админа
curl -c cookies.txt -X POST https://gymlog-api.bxedi.workers.dev/api/auth/sign-in/email \
  -H 'content-type: application/json' \
  -d '{"email":"you@example.com","password":"..."}'

# 2. Новый пользователь
curl -b cookies.txt -X POST https://gymlog-api.bxedi.workers.dev/admin/users \
  -H 'content-type: application/json' \
  -d '{"email":"user@example.com","password":"длинный-пароль","name":"User"}'

# 3. Список / бан / разбан
curl -s -b cookies.txt https://gymlog-api.bxedi.workers.dev/admin/users
```

Бан удаляет сессии **и** OAuth access/refresh/consent этого пользователя, иначе
он мог бы обновлять токен ещё 30 дней. Аудит зарегистрированных клиентов:

```bash
curl -s -b cookies.txt https://gymlog-api.bxedi.workers.dev/admin/oauth-clients
```

### Ограничение частоты

Встроенный лимитер Better Auth хранит счётчики в памяти изолята, а на Workers
изолятов много, поэтому реальную защиту от перебора пароля нужно вешать на
Cloudflare: WAF → Rate limiting rules для
`/sign-in`, `/api/auth/oauth2/authorize` и `/api/auth/spa/refresh`
(например, 10 запросов/10 минут с одного IP; блокировка на 10 минут).

### GitHub Pages

В Actions → Variables репозитория заданы:

- `VITE_API_URL=https://gymlog-api.bxedi.workers.dev`
- `VITE_OAUTH_CLIENT_ID=gymlog-spa`

Workflow прокидывает их в `npm run build`. `404.html` копируется из
`index.html`, поэтому deep link `/gymlog/oauth/callback` открывает приложение.

## MCP-клиенты

- URL коннектора: `https://gymlog-api.bxedi.workers.dev/mcp`
- Discovery: `https://gymlog-api.bxedi.workers.dev/.well-known/oauth-protected-resource/mcp`
- Authorization Server: `https://gymlog-api.bxedi.workers.dev/api/auth`
- Scopes: `gymlog:read`, `gymlog:write` (плюс `offline_access` для refresh token)
- MCP Inspector: вставьте `/mcp`, пройдите OAuth, вызовите `get_exercise_facets`.

Подробности и примеры инструментов — [`docs/mcp.md`](./docs/mcp.md).

## Sync

SPA синхронизирует полный `WorkoutBundle` и получает полный union. Правки
скалярных полей и подходов применяются по `updatedAt` (last-writer-wins), а не
размножаются дублями. Удаление тренировки — отдельная явная операция (soft
delete); свои упражнения при удалении скрываются (`is_active = 0`), чтобы не
оставить висячие ссылки. Sync привязан к аккаунту: в браузере хранится маркер
владельца, и данные прошлого пользователя не загружаются в новый аккаунт.
Подробности, union-правила и ограничения — [`docs/sync.md`](./docs/sync.md).

## Тесты

```bash
cd server
npm run typecheck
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
- **Нет публичной регистрации пользователей**, соцлогина, восстановления пароля
  и рассылок. OAuth-клиенты тоже не регистрируются динамически: SPA и клиенты
  с CIMD работают сразу, остальных заводит админ через `/admin/oauth-clients`.
- **Нет версий/истории sync.** Последняя запись MCP пишется в `mcp_audit` для
  `undo_last_change`; это не event sourcing.
- **SPA удаления.** Синк не удаляет; локальные удаления хранятся в tombstone,
  чтобы union не воскрешал их. Серверное удаление — dashboard/MCP.
- **Кардио в каталоге.** У 28 кардио-упражнений нет одной из 11 мышечных групп;
  resolver даёт им fallback `core`, чтобы колонка `primary_muscle_group_id`
  оставалась NOT NULL, а словарь — ровно 11 групп.

## Скрипты

```bash
npm run typecheck
npm test
npm run dev
npm run deploy
npm run db:migrate:local
npm run db:migrate:remote
npm run seed
npm run seed:remote
npm run auth:generate   # пересобрать migrations/0001_better_auth.sql
```
