# Gymlog API (Go)

The Gymlog backend written in Go. It provides:

- approval-first email/password accounts with server-rendered sign-in,
  registration, account and admin pages in English and Russian;
- OAuth 2.1 authorization-code + PKCE for the SPA and MCP clients, refresh
  tokens, consent, CIMD client metadata documents and standards discovery;
- `/api/sync` with the same merge, soft-delete, tombstone and ownership rules;
- the `/mcp` Streamable HTTP server with the same 19 tools, idempotency,
  audit trail, confirm tokens and undo;
- the seeded exercise catalog, search, aliases, facets and Russian labels;
- durable rate limits, CSRF, security headers, audit logging and complete
  account deletion.

The service uses chi for routing, GORM with PostgreSQL or pure-Go SQLite,
`golang-jwt` RS256 access/ID tokens, Argon2id password hashes and embedded
HTML templates and assets. The HTTP API, database tables, columns and indexes
match the previous backend.

## Layout

```
main.go             HTTP router, middleware, CLI commands and OAuth provisioning
config.go           environment configuration
db.go               database connection and SQLite/PostgreSQL schema
models.go           GORM models for every table
accounts.go         users, sessions, approvals and password hashing
security.go         cookies, CSRF, HMAC identifiers, signed OAuth queries
i18n.go             English/Russian copy (228 keys)
templating.go       HTML template rendering, formatting and helpers
oauth*.go           OAuth/JWT, token grants, discovery and consent
pages_routes.go     home, sign-in, registration, sign-out and consent pages
spa_routes.go       SPA token exchange and refresh
account_routes.go   account page, password change and account deletion
admin_routes.go     admin JSON API and server-rendered admin panel
sync*.go            /api/sync merge, tombstones and ownership rules
exercises.go        catalog facets, search, exercise cards and custom exercises
workouts.go         workouts, history, summaries, sets and profile
mcp.go              /mcp Streamable HTTP JSON-RPC server and tools
audit.go            MCP audit snapshots and undo
pending.go          one-time delete confirmation tokens
idempotency.go      request_id idempotency for MCP writes
rate_limit.go       durable database-backed rate limits
assets/             embedded templates, styles, i18n and exercise catalog
*_test.go           integration and unit test suite on SQLite
```

## Local setup

Requires Go 1.24+.

```bash
cd backend
cp .env.example .env          # set DATABASE_URL and secrets
go run . migrate
go run . seed
go run . provision-clients
go run . serve
```

The server listens on `0.0.0.0:8000` by default (`HOST` and `PORT` override
it). The API home is `/`, health is `/health`. PostgreSQL is recommended for
production; SQLite (`sqlite+aiosqlite:///./gymlog.db` or `sqlite:///...`) works
for local development.

### CLI commands

| Command | Purpose |
| --- | --- |
| `migrate` (or `schema`) | Create or update the database schema idempotently. |
| `seed` (or `seed-catalog`) | Seed the embedded 1,324-exercise catalog; pass a JSON path to import another file. |
| `provision-clients [base-url]` | Idempotently create the `gymlog-spa` and `gymlog-agent` OAuth clients and resources. |
| `serve` | Run the HTTP server (default command). |
| `version` | Print the server version. |

### Environment

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL URL or SQLite URL. `postgres://` is normalized to `postgresql://`; `sqlite+aiosqlite:///...` is accepted. |
| `BETTER_AUTH_URL` | Public API origin, used for OAuth issuer/resource URLs. Falls back to `FASTAPI_PUBLIC_URL` and then `http://localhost:8000`. |
| `APP_ORIGIN` | SPA origin allowed by CORS and Origin checks, default `http://localhost:5173`. |
| `APP_HOME_URL` | Public SPA URL used by “Open Gymlog” links; falls back to `APP_ORIGIN`. |
| `BETTER_AUTH_SECRET` | HMAC secret for CSRF-adjacent identifiers and signed consent queries; at least 32 random characters. |
| `ADMIN_BOOTSTRAP_TOKEN` | One-time token for `POST /admin/bootstrap`. Leave empty to disable bootstrap. |
| `SESSION_TTL_SECONDS` | Session lifetime, default 7 days. |
| `ACCESS_TOKEN_TTL_SECONDS` | OAuth access token TTL, default 1 hour. |
| `REFRESH_TOKEN_TTL_SECONDS` | Refresh token TTL, default 30 days. |
| `MAX_SYNC_PAYLOAD_BYTES` | Maximum `/api/sync` request body, default 8 MB. |

Generate secrets with `openssl rand -base64 48`.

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

The SPA client is `gymlog-spa` (PKCE, no secret). Provision the public clients
and resource identifiers after the final public URL is known:

```bash
BETTER_AUTH_URL=https://your-app.example.com go run . provision-clients
```

The command is idempotent and does not overwrite `disabled`, so revoking a
client is `disabled = true` rather than a delete. An administrator can also
manage clients with `GET/POST /admin/oauth-clients`.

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
the server address in Settings) to the API URL.

## Tests

```bash
cd backend
go test -count=1 ./...
go vet ./...
```

The suite covers discovery/CORS/hardening, bootstrap and admin CSRF, approval
registration, sign-in and `next`, full PKCE authorization with consent, audience
separation, refresh replay and revocation, sync unions and tombstones,
foreign-ID rejection, custom exercises, MCP vocabulary/read/write/idempotency/
confirm/undo, account password change and OAuth revocation, account deletion
cleanup, admin soft-delete and restore, ban/unban, permanent deletion and rate
limits.

## Docker and GitHub Container Registry

`backend/Dockerfile` builds a static Go binary and a small non-root runtime
image. Build locally with:

```bash
docker build -t gymlog-api backend
docker run --rm -p 8000:8000 \
  -e DATABASE_URL='postgresql://...' \
  -e BETTER_AUTH_URL='http://localhost:8000' \
  -e APP_ORIGIN='http://localhost:5173' \
  -e BETTER_AUTH_SECRET='replace-with-a-long-random-secret' \
  -e ADMIN_BOOTSTRAP_TOKEN='replace-with-a-bootstrap-token' \
  gymlog-api
```

Pushes that change `backend/` run `.github/workflows/deploy-api.yml`: it runs
the Go tests and vet, builds the image and pushes it to GitHub Container
Registry as `ghcr.io/<owner>/<repo>` (tagged `latest` and `sha-<commit>`).
The container runs `serve` by default, which ensures the schema exists. After
the first deployment, run the one-time initialization against the production
database:

```bash
docker run --rm ghcr.io/<owner>/<repo> seed
docker run --rm -e BETTER_AUTH_URL='https://your-app.example.com' ghcr.io/<owner>/<repo> provision-clients
```

Then bootstrap the first administrator with the deployed URL and the bootstrap
token, and check:

```bash
curl https://your-app.example.com/health
curl https://your-app.example.com/.well-known/oauth-protected-resource/mcp
curl -X POST https://your-app.example.com/mcp \
  -H 'content-type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

The last request returns `401` with `WWW-Authenticate` and the resource metadata
URL.

## Database compatibility

The schema keeps the existing table and column names, so the Go backend can run
against a database created by the legacy backend. Existing users keep working:
Better Auth's legacy `salt:hex` scrypt hashes are verified and upgraded to
Argon2id on the next successful sign-in. The exercise catalog is seeded
idempotently by dataset id.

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
