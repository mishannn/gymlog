# Gymlog API (Django)

Django implementation of the Gymlog backend. Every HTTP/JSON API route, OAuth
discovery route and the MCP endpoint is exposed through Django Ninja with an
OpenAPI schema; the API preserves the existing HTTP and MCP contracts used by
the SPA with a migration-managed database schema.

## What is included

- approval-first email/password accounts, compatible Argon2id and legacy
  Better Auth scrypt hashes, durable rate limits and security headers;
- OAuth 2.1 Authorization Code + PKCE for the SPA and MCP clients, refresh-token
  rotation/replay protection, RS256 JWTs, resource audiences, CIMD discovery and
  SSRF guards, and pinned metadata fallbacks for known clients;
- `/api/catalog/common` — public read-only snapshot of the common exercise and
  food catalog with a stable content revision for one-way client replication;
- `/api/sync` for workouts, custom exercises, meals and the personal food
  catalog with merge, ownership checks, soft deletes, tombstones and atomic
  rollback across both domains; workout entries and meal items keep snapshots
  of names and nutrition values;
- `/mcp` Streamable HTTP JSON-RPC with 28 tools, request-id idempotency,
  two-step deletion confirmations, audit snapshots and undo;
- the seeded 1,324-exercise catalog, personal exercises, workout history,
  progress summaries, profiles and nutrition totals;
- Django admin for registrations, users, roles, bans, permanent deletion,
  workout soft-delete/restore, OAuth clients and audit inspection;
- Russian/English sign-in, registration, consent, account and admin pages.

## Local setup

Python 3.12+ and [uv](https://docs.astral.sh/uv/) are required. SQLite is the
local default; PostgreSQL 17 is used in production and supported by the tests.

```bash
cd backend
cp .env.example .env
uv sync
uv run python manage.py migrate
uv run python manage.py seed_training
uv run python manage.py provision_clients
uv run python manage.py createsuperuser
uv run python manage.py runserver 0.0.0.0:8000
```

The first administrator can also be created without an interactive prompt:

```bash
ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='long-password' ADMIN_NAME=Admin \
  uv run python manage.py bootstrap_admin
```

## Configuration

The public deployment variable names are preserved. See `.env.example`.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Django database URL; PostgreSQL in production, SQLite locally. |
| `BETTER_AUTH_URL` | Public API origin used for OAuth issuer, audiences and links. |
| `APP_ORIGIN` | Browser application origin allowed by CORS and form-origin checks. |
| `APP_HOME_URL` | Public application URL used by links back to Gymlog. |
| `DJANGO_SECRET_KEY` | Django secret key. Generate independently from OAuth secrets. |
| `BETTER_AUTH_SECRET` | Application HMAC secret. Generate a long random value. |
| `ALLOWED_HOSTS` | Comma-separated host names accepted by Django. |
| `SESSION_TTL_SECONDS` | Public cookie session lifetime, default 7 days. |
| `ACCESS_TOKEN_TTL_SECONDS` | OAuth access-token lifetime, default 1 hour. |
| `REFRESH_TOKEN_TTL_SECONDS` | OAuth refresh-token lifetime, default 30 days. |
| `MAX_SYNC_PAYLOAD_BYTES` | Maximum `/api/sync` body, default 8 MiB. |

HTTPS origins automatically enable Secure cookies, HSTS and HTTPS-only OAuth
metadata.

## Commands

| Command | Purpose |
| --- | --- |
| `migrate` | Apply the new Django schema. |
| `seed_training` | Idempotently import the embedded exercise catalog. |
| `provision_clients` | Create/update the `gymlog-spa` and `gymlog-agent` clients and resources. |
| `bootstrap_admin` | Create the first approved administrator. |

## Tests

```bash
uv run pytest
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
```

The suite covers accounts and admin safeguards, OAuth/CIMD, sync conflicts and
tombstones, all MCP tools with idempotency/confirm/undo, catalog and nutrition
invariants, and browser-style end-to-end flows. CI runs the suite against both
SQLite and PostgreSQL 17.

## URLs

The SPA keeps using the same OAuth, discovery, `/api/sync`, `/mcp`, `/account`
and sign-in URLs. All API, OAuth and MCP routes are Django Ninja operations;
OpenAPI is available at `/api/openapi.json` and interactive docs at `/api/docs`.
Server-rendered pages (`/`, `/sign-in`, `/consent`, `/account`) remain regular
Django views. The retired Go admin panel and its JSON admin API are replaced
by Django admin at `/admin/`.

## Deployment

`Dockerfile` builds a non-root Gunicorn image. `collectstatic` runs during the
image build and WhiteNoise serves Django admin assets. The container applies
pending migrations before starting Gunicorn.
