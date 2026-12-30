# Gymlog API (Go)

The Gymlog backend written in Go. It provides:

- approval-first email/password accounts with server-rendered sign-in,
  registration, account and admin pages in English and Russian;
- OAuth 2.1 authorization-code + PKCE for the SPA and MCP clients, refresh
  tokens, consent, CIMD client metadata documents and standards discovery;
- `/api/sync` for workouts, meals and the personal food catalog with merge,
  soft-delete, tombstone and ownership rules;
- the `/mcp` Streamable HTTP server with the same 28 tools, idempotency,
  audit trail, confirm tokens and undo;
- the seeded exercise catalog, search, aliases, facets and Russian labels;
- a personal food catalog with optional calories, meals and meal items with amounts and units (`g`, `ml`, `pcs`);
- durable rate limits, CSRF, security headers, audit logging and complete
  account deletion.

## Stack

The backend is built with widely used Go libraries instead of hand-written
plumbing:

- [chi](https://github.com/go-chi/chi) for routing;
- [sqlc](https://sqlc.dev/) for type-safe SQL generated from `*.sql` query
  files and a checked-in schema (no ORM, no reflection);
- `database/sql` with [pgx/v5](https://github.com/jackc/pgx) for PostgreSQL
  and pure-Go [modernc.org/sqlite](https://gitlab.com/cznic/sqlite) for SQLite;
- [goose](https://github.com/pressly/goose) for embedded, versioned migrations
  for both dialects;
- [Squirrel](https://github.com/Masterminds/squirrel) for the few genuinely
  dynamic filters (exercise search and admin workout search);
- `golang-jwt` RS256 access/ID tokens, Argon2id password hashes and embedded
  HTML templates/assets.

SQLC generates one package (`internal/database/sqlc`) that works against both
PostgreSQL and SQLite: query files use numbered `$N` placeholders, which both
drivers accept, and the canonical PostgreSQL schema drives type generation.
The few bulk `IN (...)` lookups that sqlc cannot generate statically live in
`internal/database/batch.go`; all regular reads and writes go through
generated sqlc methods.

## Architecture

```
main.go                      tiny entrypoint: calls internal/app.Main
internal/
  app/                       CLI (serve, migrate, seed, provision-clients, version),
                             server lifecycle and graceful shutdown
  config/                    environment configuration and URL normalization
  database/                  connection pool, Store/InTx, batch helpers
    migrations/postgres/     goose migrations (canonical schema for sqlc)
    migrations/sqlite/       goose migrations for SQLite
    queries/*.sql            sqlc query sources
    sqlc/                    generated typed queries and models
  services/                  service aggregate (Set) and transaction binding
  accounts/                  users, credential accounts, sessions, approvals, deletion
  oauth/                     JWK/JWT, grants, clients, consent, CIMD, metadata
  exercises/                 catalog search, resolution, custom exercises, seeding, sync merge
  workouts/                  workouts, sets, history, week summaries, profile, snapshots
  nutrition/                 food catalog, meals, meal items, snapshots and ownership checks
  syncsvc/                   /api/sync merge, nutrition sync, tombstones and ownership rules
  audit/                     MCP audit snapshots/undo and admin audit feed
  idempotency/               request_id idempotency and one-time confirm tokens
  ratelimit/                 durable database-backed rate limits
  admin/                     admin queries: user views, stats, workout search, OAuth clients
  mcpserver/                 MCP Streamable HTTP JSON-RPC server and 28 tools
  httpapi/                   chi router, middleware and HTTP/SSR handlers
  httpx/                     JSON/response/form helpers
  apperr/                    domain errors with stable codes and HTTP mapping
  security/                  passwords, tokens, cookies, CSRF, HMAC query signing
  catalog/                   embedded catalog definitions and text normalization
  web/                       i18n, template helpers and Renderer
  assets/                    embedded templates, styles, i18n and exercise catalog
*_test.go                    end-to-end HTTP + unit test suite
```

### Services, transactions and minimal boilerplate

Every domain service is a small struct over `*database.Store`, which embeds
the generated `*sqlc.Queries` and the active `DBTX` (pool or transaction):

```go
type Service struct { Store *database.Store }
func (s *Service) GetUserByID(ctx context.Context, id string) (*sqlc.User, error) {
    user, err := s.Store.GetUserByID(ctx, id)
    ...
}
```

`internal/services.Set` is the single wiring point. `Set.WithStore(store)`
returns a complete set of services bound to a transaction, so a handler or MCP
write can write:

```go
err := s.Services.InTx(ctx, func(tx *services.Set) error {
    user, err := tx.Accounts.CreateUser(ctx, ...)
    if err != nil { return err }
    return audit.RecordAdminAudit(ctx, tx.Store, ...)
})
```

That gives one transaction helper, one error model and one place to add a new
service, instead of repeating connection/transaction boilerplate in each
feature. Errors are `*apperr.ToolError` (stable machine codes for MCP/JSON),
`*apperr.AuthError` (Bearer challenges) or `*apperr.HTTPError` (explicit HTTP
status); HTTP handlers map them in one place.

## Local setup

Requires Go 1.24+.

```bash
cd backend
cp .env.example .env          # set DATABASE_URL and secrets
go install github.com/sqlc-dev/sqlc/cmd/sqlc@v1.29.0
go run . migrate
go run . seed
go run . provision-clients
go run . serve
```

A `Makefile` wraps the common commands: `make generate`, `make test`,
`make vet`, `make migrate`, `make seed`, `make provision-clients`, `make run`.
After editing files in `internal/database/queries/` or a migration, run
`make generate` (or `sqlc generate`) and commit the regenerated
`internal/database/sqlc/` package.

The server listens on `0.0.0.0:8000` by default (`HOST` and `PORT` override
it). The API home is `/`, health is `/health`. PostgreSQL is recommended for
production; SQLite (`sqlite+aiosqlite:///./gymlog.db` or `sqlite:///...`) works
for local development.

### CLI commands

| Command | Purpose |
| --- | --- |
| `migrate` (or `schema`) | Apply embedded goose migrations idempotently. |
| `seed` (or `seed-catalog`) | Seed the embedded 1,324-exercise catalog; pass a JSON path to import another file. |
| `provision-clients [base-url]` | Idempotently create the `gymlog-spa` and `gymlog-agent` OAuth clients and resources. |
| `serve` | Run the HTTP server (default command). |
| `version` | Print the server version. |

### Environment

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL URL or SQLite URL. `postgres://` is normalized to `postgresql://`; `sqlite+aiosqlite:///...` is accepted. |
| `BETTER_AUTH_URL` | Public API origin, used for OAuth issuer/resource URLs. Falls back to `http://localhost:8000`. |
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

Clients that support OAuth Client ID Metadata Documents (CIMD) do not need a
pre-registered `client_id`: authorization server metadata advertises
`client_id_metadata_document_supported: true`, and an HTTPS URL used as
`client_id` is resolved by fetching the JSON metadata document at that URL.
The fetch is HTTPS-only, refuses redirects, non-JSON responses, bodies over
5 KiB, private/special-use addresses (including DNS answers) and IP literals.
The document must contain a matching `client_id`, `client_name`, valid
`redirect_uris`, the `none` token endpoint auth method, and
`authorization_code`/`code` in its grant/response types. Resolved documents
are cached for up to an hour and re-fetched when stale; regular user consent
is still required.

For known clients whose metadata endpoints block server-side fetches (WAF
challenges or regional redirects), pinned copies of their public documents are
embedded in `internal/oauth/cimd_fallbacks/`. They are used only when the live
fetch for the exact same `client_id` fails: ChatGPT, Codex, Claude, Claude
Code, Grok, Cursor, VS Code and Google Antigravity. Unknown URLs still fail
closed when their document cannot be fetched. For CIMD clients, loopback
redirect URIs (`localhost`, `127.0.0.1`, `::1`) are matched ignoring the port,
as RFC 8252 requires, so
native clients can use ephemeral callback ports while pre-registered clients
keep exact matching.

## Sync and MCP

- SPA authorization: `GET /api/auth/oauth2/authorize` (PKCE S256), token
  exchange via `POST /api/auth/spa/exchange`, refresh via
  `POST /api/auth/spa/refresh`.
- Sync: `GET/POST /api/sync` with a Bearer access token whose audience is
  `<BETTER_AUTH_URL>/api`; write requests need `gymlog:write`. Nutrition fields
  (`foodItems`, `meals`, `deletedMealIds`, `deletedMealItemIds`) are additive;
  older clients that send only `workouts` keep working. Deploy the backend
  before a frontend that syncs nutrition. Meal and meal-item deletion uses
  `deleted_at` tombstones; food catalog deletion uses an `is_active=false`
  tombstone so historical meals keep resolving the name.
  Food names are unique per owner after normalization; sync merges duplicate
  names from different devices and remaps meal item references. Food calories
  are nullable and additive: `g`/`ml` store kcal per 100 g/ml, `pcs` stores kcal
  per piece. Older clients that omit `calories` keep the existing value; an
  explicit `null` clears it. Meal responses include computed item `calories`
  and bundle-level `calories` / `calories_complete`.
- MCP: `POST /mcp` with a token whose audience is `<BETTER_AUTH_URL>/mcp`.
  Scopes: `gymlog:read`, `gymlog:write`, optionally `offline_access`.
- Discovery:
  - `/.well-known/oauth-protected-resource/mcp`
  - `/.well-known/oauth-protected-resource/api`
  - `/.well-known/oauth-authorization-server/api/auth`
  - `/.well-known/openid-configuration`
- `delete_workout`, `delete_meal` and `delete_food_item` need a second call
  with the returned `confirm_token` (5-minute TTL). Food item deletion removes it
  from the catalog, search and picker while past meals keep its name.
  `undo_last_change` rolls back the latest MCP write, including meal and food
  catalog changes.
- Nutrition MCP tools: `search_food_items`, `list_meals`, `get_meal` (read) and
  `create_food_item`, `update_food_item`, `delete_food_item`, `log_meal`,
  `update_meal`, `delete_meal` (write). Food tools accept optional `calories`
  (per 100 g/ml for `g`/`ml`, per piece for `pcs`), and meal responses include
  computed item calories and totals with `calories_complete`. `log_meal`
  resolves `food_item` by id or name, defaults `unit` from the catalog, and
  refuses unknown, ambiguous or deleted items instead of creating them
  silently. `update_meal` with `items` replaces the complete list while
  preserving existing item ids for the same food; omitted items are
  soft-deleted.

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
confirm/undo, nutrition MCP tools and calories, meal/food sync tombstones and name remapping,
account password change and OAuth revocation, account deletion cleanup, admin
soft-delete and restore, ban/unban, permanent deletion and rate limits.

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
On `main` it then triggers a Coolify deployment via `POST /api/v1/deploy`
using the `COOLIFY_URL` variable and `COOLIFY_API_TOKEN`, `COOLIFY_APP_UUID`
secrets; if they are not configured, that step is skipped with a warning.
The container runs `serve` by default, which applies embedded migrations. After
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

Migrations keep the existing table and column names and are idempotent, so the
Go backend can run against a database created by the legacy backend. Existing
users keep working: Better Auth's legacy `salt:hex` scrypt hashes are verified
and upgraded to Argon2id on the next successful sign-in. The exercise catalog is
seeded idempotently by dataset id.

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
