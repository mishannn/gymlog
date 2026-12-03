# Gymlog API

Gymlog backend on Cloudflare Workers: D1, Better Auth (email/password and OAuth 2.1
for MCP), the `/mcp` endpoint, the `/api/sync` sync API and sign-in/consent pages.
The SPA stays offline-first: the server stores a copy of the data and gives MCP
clients access. Sign-in and consent pages follow the browser `Accept-Language`:
Russian when the primary language is Russian, English otherwise.

## Structure

```
src/
  index.ts          Hono app: middleware, routes, error handling
  env.ts            Env and derived URLs (MCP/sync come from BETTER_AUTH_URL)
  auth.ts           Better Auth: plugins, OAuth, instance cache
  api-auth.ts       Bearer token validation for /api/sync
  i18n.ts           English/Russian copy for server-rendered pages
  views/            JSX pages (Hono JSX, auto-escaping)
  routes/           admin, pages, sync, spa-auth
  services/         exercises, workouts, sync, audit, idempotency
  catalog/          vocabulary, resolver, seed
  mcp/              MCP server and tools
  db/               Drizzle schemas for the domain and Better Auth
migrations/         SQL for D1
scripts/            seed, generate-auth
test/               unit + Miniflare/D1 integration
```

## Local run

You need Node 22+ and npm.

```bash
cd server
npm install
cp .dev.vars.example .dev.vars   # set BETTER_AUTH_SECRET and ADMIN_BOOTSTRAP_TOKEN

npm exec wrangler d1 migrations apply gymlog --local
npm run seed
npm run dev
```

`BETTER_AUTH_URL` sets the Worker origin; the MCP (`/mcp`) and sync (`/api`)
resources are derived from it. Local values: API/MCP `http://localhost:8787`,
SPA `http://localhost:5173`, callback `http://localhost:5173/oauth/callback`.

### Verification

```bash
curl -s http://localhost:8787/health
curl -s http://localhost:8787/.well-known/oauth-protected-resource/mcp
curl -i -X POST http://localhost:8787/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

The last request returns `401` with `WWW-Authenticate` and a link to
`/.well-known/oauth-protected-resource/mcp`.

## Administrator and OAuth clients

There is no public registration. The first user is created with the bootstrap token:

```bash
curl -X POST http://localhost:8787/admin/bootstrap \
  -H 'content-type: application/json' \
  -H "X-Bootstrap-Token: $ADMIN_BOOTSTRAP_TOKEN" \
  -d '{"email":"admin@example.com","password":"long-password","name":"Admin"}'
```

A repeated call returns `409`. After that an admin session is required (the cookie
from `POST /api/auth/sign-in/email`):

```bash
curl -c cookies.txt -X POST http://localhost:8787/api/auth/sign-in/email \
  -H 'content-type: application/json' \
  -d '{"email":"admin@example.com","password":"long-password"}'

curl -b cookies.txt -X POST http://localhost:8787/admin/users \
  -H 'content-type: application/json' \
  -d '{"email":"user@example.com","password":"long-password","name":"User"}'
```

The public SPA OAuth client (`gymlog-spa`, PKCE) is created the same way with
`POST /admin/oauth-clients`. Pre-created clients live in
`provision/clients.sql`; CI applies that file after migrations. Revoking a client
means setting `disabled = 1`, not deleting the row.

## Production

Worker: `https://gymlog-api.bxedi.workers.dev`, D1: `gymlog`
(id in `wrangler.jsonc`). To update:

```bash
cd server
npm run db:migrate:remote
npx wrangler deploy
```

Secrets are stored only in the Worker:

```bash
npx wrangler secret put BETTER_AUTH_SECRET
npx wrangler secret put ADMIN_BOOTSTRAP_TOKEN
```

The `.github/workflows/deploy-api.yml` workflow runs on a push to `main` with
changes under `server/` and performs typecheck, tests, D1 migrations and
`wrangler deploy`. It needs the `CLOUDFLARE_API_TOKEN` secret and the
`CLOUDFLARE_ACCOUNT_ID` variable. The catalog is re-uploaded manually:
Actions → "Deploy API to Cloudflare" → `seed=true`.

## MCP and sync

- MCP: `https://gymlog-api.bxedi.workers.dev/mcp`, scopes `gymlog:read` and
  `gymlog:write` (+ `offline_access` for a refresh token).
- Sync: `GET/POST /api/sync`, accessed with a Bearer token whose audience is
  `<BETTER_AUTH_URL>/api`. The SPA passes `resource` during authorization. Workouts
  and sets deleted in the SPA arrive in `deletedWorkoutIds` / `deletedSetIds`: the
  server sets `deletedAt` (soft delete), so MCP and other devices do not see them,
  and a repeated push does not resurrect them.
- An MCP client with CIMD connects by URL. Clients with a fixed callback need a
  `client_id`; they are created through `/admin/oauth-clients` or
  `provision/clients.sql`.
- Better Auth's built-in rate limiter lives in isolate memory, so configure
  password-guessing protection in Cloudflare WAF for `/sign-in`,
  `/api/auth/oauth2/authorize` and `/api/auth/spa/refresh`.

## Tests

```bash
npm run typecheck
npm test
```

Tests run in `@cloudflare/vitest-pool-workers` + Miniflare/D1: migrations,
bootstrap, OAuth discovery, the full PKCE flow, MCP tools, sync union,
idempotency, user isolation, confirm token, undo.
