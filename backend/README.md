# Gymlog API (Python)

The Gymlog backend rewritten in Python with FastAPI, SQLAlchemy 2, Alembic and
PostgreSQL. It provides the same product surface as the previous Cloudflare
Worker:

- approval-first email/password accounts with server-rendered sign-in,
  registration, account and admin pages in English and Russian;
- OAuth 2.1 authorization-code + PKCE for the SPA and MCP clients, refresh
  tokens, consent, CIMD client metadata documents and standards discovery;
- `/api/sync` with the same merge, soft-delete, tombstone and ownership rules;
- the `/mcp` Streamable HTTP server with the same 18 tools, idempotency,
  audit trail, confirm tokens and undo;
- the seeded exercise catalog, search, aliases, facets and Russian labels;
- durable rate limits, CSRF, security headers, audit logging and complete
  account deletion.

## Layout

```
app/
  main.py             FastAPI app, middleware and exception envelopes
  config.py           pydantic-settings (DATABASE_URL, base URL, secrets)
  db.py               async SQLAlchemy engine/session
  models.py           all tables, including the Better Auth-compatible tables
  security.py         password hashes, sessions, CSRF, HMAC and signed queries
  i18n.py             English/Russian copy (228 keys)
  templating.py       Jinja2 rendering, formatting and cookies
  routes/             auth pages, OAuth, sync, SPA token exchange, account, admin
  services/           accounts, exercises, workouts, sync, OAuth, rate limits, audit
  mcp/                MCP server and tools
  templates/          SSR templates
  static/             the two ported stylesheets
  data/exercises.json the 1,324-exercise catalog
alembic/              initial migration and migration environment
scripts/              migrate, seed, provision OAuth clients
tests/                pytest suite on SQLite
```

## Local setup

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
cd backend
uv sync
cp .env.example .env          # set DATABASE_URL and secrets
uv run alembic upgrade head
uv run python scripts/seed.py
uv run fastapi dev
```

The app is at `http://127.0.0.1:8000`; the API home is `/`, health is
`/health`. Use a local PostgreSQL or any Postgres URL. Tests use SQLite and do
not need a server.

### Environment

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL URL. `postgres://` and `postgresql://` are normalized to psycopg. |
| `BETTER_AUTH_URL` | Public API origin, used for OAuth issuer/resource URLs. Falls back to `FASTAPI_PUBLIC_URL` (set by FastAPI Cloud) and then `http://localhost:8000`. |
| `APP_ORIGIN` | SPA origin allowed by CORS and Origin checks, default `http://localhost:5173`. |
| `APP_HOME_URL` | Public SPA URL used by “Open Gymlog” links; falls back to `APP_ORIGIN`. |
| `BETTER_AUTH_SECRET` | HMAC secret for CSRF-adjacent identifiers and signed consent queries; at least 32 random characters. |
| `ADMIN_BOOTSTRAP_TOKEN` | One-time token for `POST /admin/bootstrap`. Leave empty to disable bootstrap. |
| `SESSION_TTL_SECONDS` | Session lifetime, default 7 days. |
| `ACCESS_TOKEN_TTL_SECONDS` | OAuth access token TTL, default 1 hour. |
| `REFRESH_TOKEN_TTL_SECONDS` | Refresh token TTL, default 30 days. |

Generate secrets with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

### First administrator

```bash
curl -X POST http://127.0.0.1:8000/admin/bootstrap \
  -H 'content-type: application/json' \
  -H "X-Bootstrap-Token: $ADMIN_BOOTSTRAP_TOKEN" \
  -d '{"email":"admin@example.com","password":"long-password","name":"Admin"}'
```

A repeated call returns `409`; invalid tokens are rate-limited. Accounts created
from the admin API or panel are approved immediately. Public `/register`
creates a pending account that cannot sign in until approved. Approval rows are
the source of truth; a missing row means an administrator-created account.

### OAuth clients

The SPA client is `gymlog-spa` (PKCE, no secret). Provision the production
clients and resource identifiers after the final public URL is known:

```bash
BETTER_AUTH_URL=https://your-app.fastapicloud.dev \
  uv run python scripts/provision_clients.py
```

`scripts/provision_clients.py` is idempotent and does not overwrite
`disabled`, so revoking a client is `disabled = true` rather than a delete. An
administrator can also manage clients with `GET/POST /admin/oauth-clients`.

## Sync and MCP

- SPA authorization: `GET /api/auth/oauth2/authorize` (PKCE S256), token
  exchange via `POST /api/auth/spa/exchange`, refresh via
  `POST /api/auth/spa/refresh`.
- Sync: `GET/POST /api/sync` with a Bearer access token whose audience is
  `<BETTER_AUTH_URL>/api`; write requests need `gymlog:write`.
- MCP: `POST /mcp` with a token whose audience is `<BETTER_AUTH_URL>/mcp`.
  Scopes: `gymlog:read`, `gymlog:write`, optionally `offline_access`.
- Discovery:
  - `/.well-known/oauth-protected-resource/mcp`
  - `/.well-known/oauth-protected-resource/api`
  - `/.well-known/oauth-authorization-server/api/auth`
  - `/.well-known/openid-configuration`
- `delete_workout` needs a second call with the returned `confirm_token`
  (5-minute TTL). `undo_last_change` rolls back the latest MCP write.

The SPA reads `/api/sync` and the OAuth endpoints; set its `VITE_API_URL` (or
the server address in Settings) to the FastAPI Cloud URL. The old
`https://gymlog-api.bxedi.workers.dev` is not used by this backend.

## Tests

```bash
cd backend
uv run pytest -q
```

The suite covers discovery/CORS/hardening, bootstrap and admin CSRF, approval
registration, sign-in and `next`, full PKCE authorization with consent, audience
separation, refresh, sync unions and tombstones, foreign-ID rejection, custom
exercises, MCP vocabulary/read/write/idempotency/confirm/undo, account password
change and OAuth revocation, account deletion cleanup, admin soft-delete and
restore, ban/unban, permanent deletion and rate limits.

## Deploy to FastAPI Cloud

FastAPI Cloud runs the app from this directory; `pyproject.toml` points the CLI
at `app.main:app`:

```bash
cd backend
uv run fastapi login          # device authorization in the browser
uv run fastapi deploy
```

Before or after the first deploy, set the environment variables. With the Neon
integration connected in the FastAPI Cloud dashboard, `DATABASE_URL` is set
automatically; otherwise set it yourself as a secret:

```bash
uv run fastapi cloud env set BETTER_AUTH_SECRET '...' --secret
uv run fastapi cloud env set ADMIN_BOOTSTRAP_TOKEN '...' --secret
uv run fastapi cloud env set APP_ORIGIN 'https://mishannn.github.io'
uv run fastapi cloud env set APP_HOME_URL 'https://mishannn.github.io/gymlog/'
```

`BETTER_AUTH_URL` can be omitted: FastAPI Cloud sets `FASTAPI_PUBLIC_URL`, which
the app uses. If you use a custom domain, set `BETTER_AUTH_URL` to it explicitly.

FastAPI Cloud runs apps in `us-east-1`. Create the Neon project in
`aws-us-east-1` too: a database in another region adds roughly 100 ms to every
SQL round trip, which multiplies across the several queries an admin page runs.

Run migrations, seed and provision clients against the production database
(the direct Neon URL is preferable for DDL):

```bash
DATABASE_URL='postgresql://...' uv run alembic upgrade head
DATABASE_URL='postgresql://...' uv run python scripts/seed.py
BETTER_AUTH_URL='https://your-app.fastapicloud.dev' \
  DATABASE_URL='postgresql://...' uv run python scripts/provision_clients.py
```

Then bootstrap the first administrator with the deployed URL and the bootstrap
token, and check:

```bash
curl https://your-app.fastapicloud.dev/health
curl https://your-app.fastapicloud.dev/.well-known/oauth-protected-resource/mcp
curl -X POST https://your-app.fastapicloud.dev/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

The last request returns `401` with `WWW-Authenticate` and the resource metadata
URL.

## Migrating the previous database

The models intentionally keep the previous table and column names. Pointing
`DATABASE_URL` at the old Neon database and running `alembic upgrade head`
creates only the new `oauth_authorization_codes` table (existing tables are
skipped). Existing users keep working: Better Auth's legacy
`salt:hex` scrypt hashes are verified and upgraded to Argon2id on the next
successful sign-in.

Old browser sessions and OAuth refresh/access tokens are not reusable by the
new implementation; users and MCP/SPA clients sign in once after the switch.
The old Worker's `/api/auth` endpoints and cookie names are not served by this
app. The exercise catalog is seeded idempotently by dataset id.

## Operational notes

- Every response gets CSP, `X-Frame-Options: DENY`, `nosniff`,
  `Referrer-Policy: no-referrer`, Permissions-Policy, `Cache-Control: no-store`
  and HSTS on HTTPS. Account/admin pages add `X-Robots-Tag: noindex` and a
  robots meta tag.
- Cookie-authenticated forms use a random double-submit `gymlog_csrf` token;
  JSON admin calls send `X-CSRF-Token` from `GET /admin/csrf`. Bearer APIs never
  accept cookies and rely on CORS/preflight.
- Rate limits use `rate_limits` in the database: 5 per 15 minutes, 10 per hour
  and 20 per day with escalating 15-minute/1-hour/24-hour locks. Sign-in keys
  hash the email with HMAC-SHA256, so one address cannot be attacked from many
  IPs.
- Audit tables never contain passwords, cookies, bootstrap tokens or OAuth
  tokens. Account deletion anonymizes old audit rows and writes a deletion
  record without the email.

The previous TypeScript/Cloudflare implementation remains in `../server/` for
reference and can be removed once the Python backend is live.
