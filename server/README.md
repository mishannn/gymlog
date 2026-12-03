# Gymlog API

Бэкенд Gymlog на Cloudflare Workers: D1, Better Auth (email/password и OAuth 2.1
для MCP), endpoint `/mcp`, sync API `/api/sync` и страницы входа/согласия.
SPA остаётся офлайн-first: сервер хранит копию данных и даёт доступ MCP-клиентам.

## Структура

```
src/
  index.ts          Hono app: middleware, маршруты, обработка ошибок
  env.ts            Env и производные URL (MCP/sync — от BETTER_AUTH_URL)
  auth.ts           Better Auth: плагины, OAuth, кэш инстанса
  api-auth.ts       проверка Bearer-токена для /api/sync
  views/            JSX-страницы (Hono JSX, автоэкранирование)
  routes/           admin, pages, sync, spa-auth
  services/         упражнения, тренировки, sync, аудит, идемпотентность
  catalog/          словарь, resolver, сид
  mcp/              MCP server и tools
  db/               Drizzle-схемы домена и Better Auth
migrations/         SQL для D1
scripts/            seed, generate-auth
test/               unit + Miniflare/D1 integration
```

## Локальный запуск

Нужен Node 22+ и npm.

```bash
cd server
npm install
cp .dev.vars.example .dev.vars   # задайте BETTER_AUTH_SECRET и ADMIN_BOOTSTRAP_TOKEN

npm exec wrangler d1 migrations apply gymlog --local
npm run seed
npm run dev
```

`BETTER_AUTH_URL` задаёт origin Worker-а; MCP (`/mcp`) и sync (`/api`) ресурсы
вычисляются из него. Локальные значения: API/MCP `http://localhost:8787`,
SPA `http://localhost:5173`, callback `http://localhost:5173/oauth/callback`.

### Проверка

```bash
curl -s http://localhost:8787/health
curl -s http://localhost:8787/.well-known/oauth-protected-resource/mcp
curl -i -X POST http://localhost:8787/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Последний запрос возвращает `401` с `WWW-Authenticate` и ссылкой на
`/.well-known/oauth-protected-resource/mcp`.

## Администратор и OAuth-клиенты

Публичной регистрации нет. Первый пользователь создаётся bootstrap-токеном:

```bash
curl -X POST http://localhost:8787/admin/bootstrap \
  -H 'content-type: application/json' \
  -H "X-Bootstrap-Token: $ADMIN_BOOTSTRAP_TOKEN" \
  -d '{"email":"admin@example.com","password":"длинный-пароль","name":"Admin"}'
```

Повторный вызов вернёт `409`. Дальше нужна admin-сессия (cookie из
`POST /api/auth/sign-in/email`):

```bash
curl -c cookies.txt -X POST http://localhost:8787/api/auth/sign-in/email \
  -H 'content-type: application/json' \
  -d '{"email":"admin@example.com","password":"длинный-пароль"}'

curl -b cookies.txt -X POST http://localhost:8787/admin/users \
  -H 'content-type: application/json' \
  -d '{"email":"user@example.com","password":"длинный-пароль","name":"User"}'
```

Публичный OAuth-клиент SPA (`gymlog-spa`, PKCE) создаётся так же —
`POST /admin/oauth-clients`. Предсозданные клиенты лежат в
`provision/clients.sql`; CI применяет файл после миграций. Отзыв клиента —
`disabled = 1`, а не удаление строки.

## Продакшен

Worker: `https://gymlog-api.bxedi.workers.dev`, D1: `gymlog`
(id в `wrangler.jsonc`). Обновление:

```bash
cd server
npm run db:migrate:remote
npx wrangler deploy
```

Секреты хранятся только в Worker:

```bash
npx wrangler secret put BETTER_AUTH_SECRET
npx wrangler secret put ADMIN_BOOTSTRAP_TOKEN
```

Workflow `.github/workflows/deploy-api.yml` на push в `main` с изменениями в
`server/` запускает typecheck, тесты, миграции D1 и `wrangler deploy`. Для него
нужны secret `CLOUDFLARE_API_TOKEN` и variable `CLOUDFLARE_ACCOUNT_ID`.
Каталог перезаливается вручную: Actions → «Deploy API to Cloudflare» →
`seed=true`.

## MCP и синхронизация

- MCP: `https://gymlog-api.bxedi.workers.dev/mcp`, scopes `gymlog:read` и
  `gymlog:write` (+ `offline_access` для refresh token).
- Sync: `GET/POST /api/sync`, доступ по Bearer-токену с audience
  `<BETTER_AUTH_URL>/api`. SPA передаёт `resource` при авторизации. Удалённые
  в SPA тренировки и подходы приходят в `deletedWorkoutIds` / `deletedSetIds`:
  сервер ставит `deletedAt` (soft delete), поэтому MCP и другие устройства
  их не видят, а повторный push не воскрешает.
- MCP-клиент с CIMD подключается по URL. Клиентам с фиксированным callback
  нужен `client_id`; они заводятся через `/admin/oauth-clients` или
  `provision/clients.sql`.
- Встроенный rate limiter Better Auth живёт в памяти изолята, поэтому защиту
  от перебора пароля настраивайте в Cloudflare WAF для `/sign-in`,
  `/api/auth/oauth2/authorize` и `/api/auth/spa/refresh`.

## Тесты

```bash
npm run typecheck
npm test
```

Тесты идут в `@cloudflare/vitest-pool-workers` + Miniflare/D1: миграции,
bootstrap, OAuth discovery, полный PKCE-flow, MCP tools, sync union,
идемпотентность, изоляция пользователей, confirm token, undo.
