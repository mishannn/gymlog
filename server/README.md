# Gymlog API

Gymlog backend on Cloudflare Workers: D1, Better Auth (email/password and OAuth 2.1
for MCP), the `/mcp` endpoint, the `/api/sync` sync API, sign-in/registration/consent
pages and a server-rendered admin panel. The SPA stays offline-first: the server
stores a copy of the data and gives MCP clients access.

Public registration is enabled, but approval-first: a new account is created
pending and cannot create a session or obtain an OAuth token until an
administrator approves it. Sign-in, registration, consent and admin pages are
available in English and Russian. An explicit `lang=ru|en` wins, then the saved
cookie, then the best supported `Accept-Language`; anything else falls back to
English.

## Structure

```
src/
  index.ts          Hono app: middleware, routes, error handling
  env.ts            Env and derived URLs (MCP/sync from BETTER_AUTH_URL, app from APP_HOME_URL)
  auth.ts           Better Auth: plugins, approval hook, OAuth, rate limiting
  api-auth.ts       Bearer token validation for /api/sync
  i18n.ts           English/Russian copy and locale resolution
  lib/               CSRF, locale, security headers, safe redirects, approval state
  middleware/       Durable auth rate limiting
  views/            Hono JSX server rendering:
    layouts/        AuthLayout and ConsoleLayout document shells
    components/     shared UI primitives: buttons, cards, fields, tables, badges
    auth/           auth page widgets and page assemblies
    account/        account page widgets and assembly
    admin/          admin widgets and page assemblies
    styles/         server-rendered CSS (auth and console)
    lib/            SSR-only formatting and status helpers

  routes/           account, admin JSON API, admin panel, pages, sync, spa-auth
  services/         accounts/approval, user-data deletion, audit, rate limits, exercises, workouts, sync
  catalog/          vocabulary, resolver, seed
  mcp/              MCP server and tools
  db/               Drizzle schemas for the domain, Better Auth and security tables
migrations/         SQL for D1 (0003 adds approval, rate limits and admin audit)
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
resources are derived from it. `APP_HOME_URL` is the public URL of the app and
is used for **Open Gymlog** links. It is not the post-sign-in default: a
successful form sign-in without an OAuth query or `next` goes to `/account`.
Local values: API/MCP `http://localhost:8787`, SPA `http://localhost:5173/`
(also `APP_HOME_URL`), callback `http://localhost:5173/oauth/callback`.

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

## Accounts, approval and administrator panel

The first administrator is created with the bootstrap token:

```bash
curl -X POST http://localhost:8787/admin/bootstrap \
  -H 'content-type: application/json' \
  -H "X-Bootstrap-Token: $ADMIN_BOOTSTRAP_TOKEN" \
  -d '{"email":"admin@example.com","password":"long-password","name":"Admin"}'
```

A repeated call returns `409`, invalid tokens are rate-limited, and the
comparison is constant-time. Administrator-created accounts are approved
immediately.

Public registration goes to `/register` (email, name, password twice, CSRF,
honeypot). The account is stored with `banned = 1` and a row in `user_approval`
with `status = 'pending'`; Better Auth's built-in sign-up stays disabled, so
there is no second route around the queue. The default-ban database hook and a
second `session.create` approval check both run on the server, which means even
a direct `POST /api/auth/sign-in/email` cannot create a session for a pending
account. Approving the account clears the ban and marks the approval row
`approved`; rejecting it keeps the ban, revokes any sessions/OAuth grants and
marks it `rejected`. Existing accounts without a row are treated as approved.

### Sign-in and account pages

`GET /` always serves the API home page (with **Open Gymlog**, sign-in and
`/health` links); it does not redirect. `/health` and `/sign-in` stay available.
`POST /sign-in` completes an OAuth query first (`/api/auth/oauth2/authorize`),
then follows an explicit safe local `next`, then redirects to `/account`.
`APP_HOME_URL` is only used for **Open Gymlog** links. `GET /sign-in` sends an
existing cookie session to `/account` when there is no OAuth query or `next`;
`/sign-in?next=/admin/panel` and OAuth requests keep the form.

`/account` is a server-rendered, `noindex` page in the same visual style as the
admin panel, with EN/RU and a language switch. Without a cookie session it
redirects to `/sign-in?next=%2Faccount&lang=...`. It shows the profile (email,
name, role, registration date and approval status) and provides:

- **Change password** — current, new and confirmation fields, CSRF and
  same-origin checks, durable rate limiting by user and IP. The Worker calls
  Better Auth `change-password` with a sensitive session and
  `revokeOtherSessions: true`, copies the rotated session cookie, then deletes
  every OAuth access/refresh token and consent so the SPA and MCP clients must
  authorize again. Failures are generic; `account.password_change` is audited
  without secrets.
- **Delete account** — current password plus typing the account email. If the
  user is the last active administrator, an extra checkbox is required because
  nobody will be left to approve registrations. The Worker verifies the password
  with `verifyPassword`, signs out, then atomically deletes workouts, sets,
  workout exercises, custom exercises, aliases, profile, idempotency keys,
  pending actions, MCP audit, approval, sessions, accounts, OAuth tokens and
  consents, and the user row. `account.delete` is audited without email or
  password. The redirect is `/sign-in?deleted=1&lang=...`, and sign-in shows the
  deletion message.
- **Local copy** — the Worker cannot delete the browser's local copy. Both the
  danger zone and the post-deletion sign-in message say to clear it in the app
  under **Settings → Reset**.

The SPA signs in separately with OAuth 2.1 + PKCE from **Settings → Sync →
Sign in**. Whenever sync is configured, **Settings → Account & security** links
to `<API_URL>/account?lang=...`: signed-in users see their email and **Manage
account**, signed-out users are prompted to sign in and the link redirects
through `/sign-in?next=/account`. The admin navigation also has **My account**.
There is no SPA `/account` route. A session created by the Worker's `/sign-in` form
covers `/account`, the admin panel and other server-rendered pages, but it does
not by itself give the SPA its bearer token or start sync. The admin panel stays
at `/admin/panel` (`/admin` redirects there).

The admin UI is server-rendered at `/admin/panel` (GET `/admin` redirects there)
and requires `role=admin` plus the Better Auth session cookie. It contains:

- **Dashboard** — user/pending/active/banned/admin/workout counters, the
  registration queue and recent audit activity.
- **Users** — search by email/name, filter by pending/active/rejected/banned/admin,
  approve/reject, ban/unban, make admin/user. The last active administrator and
  your own account cannot be demoted or banned. A **Delete permanently** danger
  block requires typing the user's email, refuses self-deletion (use
  `/account`) and the last active administrator, and deletes all user data with
  the same atomic cleanup as `/account`; `user.delete` is audited without email
  or password. The local copy on the user's device is not removed.
- **Workouts** — filter by user email, date or workout id; open exercises, sets,
  deleted sets and per-workout audit; soft-delete (`deletedAt`) and restore.
- **Audit** — registrations and administrator actions. Passwords, session
  cookies, bootstrap tokens and OAuth tokens are never written to it.

Every account and admin page is `noindex`, and every form (including sign-out,
password change and deletion) has a CSRF token and an Origin check.

### JSON admin API

The existing JSON routes remain under `/admin`: `GET/POST /admin/users`,
`PATCH /admin/users/:id`, `GET/POST /admin/oauth-clients` and
`POST /admin/seed-exercises`. They authenticate with the same cookie session,
so unsafe methods also require the double-submit CSRF token. Fetch it with the
session cookie, keeping the returned cookie:

```bash
curl -b cookies.txt -c cookies.txt http://localhost:8787/admin/csrf
# {"ok":true,"token":"..."}

curl -b cookies.txt -X POST http://localhost:8787/admin/users \
  -H 'content-type: application/json' \
  -H "X-CSRF-Token: $CSRF_TOKEN" \
  -d '{"email":"user@example.com","password":"long-password","name":"User"}'
```

`GET /admin/csrf` is safe and session-only; all `POST`/`PATCH` admin JSON calls
without a matching `X-CSRF-Token` return `403`. Bearer APIs (`/api/sync`,
`/mcp`, SPA token exchange) deliberately do not use CSRF tokens: browsers do not
attach `Authorization` automatically, and their CORS allowlist/preflight remains
in force. They do not accept the cookie session either, so the modes stay
separate.

The public SPA OAuth client (`gymlog-spa`, PKCE) is created the same way with
`POST /admin/oauth-clients` (with CSRF). Pre-created clients live in
`provision/clients.sql`; CI applies that file after migrations. Revoking a client
means setting `disabled = 1`, not deleting the row.

To approve or ban in the browser, sign in at `/sign-in` and open
`/admin/panel/users`; the queue is also on `/admin/panel`. Locale can be forced
with `?lang=ru` or `?lang=en` and is saved in the `gymlog_locale` cookie.

## Production

Worker: `https://gymlog-api.bxedi.workers.dev`, app:
`https://mishannn.github.io/gymlog/`, D1: `gymlog` (id in `wrangler.jsonc`).
`APP_HOME_URL` is set in `wrangler.jsonc` for **Open Gymlog** links; the Worker
root serves the API home page and the post-login default is `/account`. To
update:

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
  `client_id`; they are created through the admin panel/API or
  `provision/clients.sql`.

## Security

- **Durable rate limiting.** `rate_limits` in D1 covers `/sign-in`, `/register`,
  `/api/auth/sign-in/*`, `/api/auth/sign-up/*`, `/api/auth/oauth2/token`,
  `/api/auth/spa/refresh`, `/api/auth/spa/exchange`, `/admin/bootstrap` and the
  password-change/deletion actions on `/account` (by user id and IP).
  The policy is 5 attempts/failures per 15 minutes, 10 per hour and 20 per day per
  IP; sign-in also hashes the email with HMAC-SHA256 (using
  `BETTER_AUTH_SECRET`) so one address cannot be attacked from many IPs.
  Locks escalate to 15 minutes, 1 hour and 24 hours, blocked responses carry
  `Retry-After`, and a successful sign-in deletes both IP and identifier keys.
  Better Auth's built-in limiter is also enabled (isolate memory) with explicit
  rules; the D1 layer is the durable one.
- **Account status.** Pending and rejected accounts keep the Better Auth `banned`
  flag, and `session.create` refuses any non-approved `user_approval` row. A
  pending account therefore cannot get a session or OAuth token through any
  route, even with the correct password.
- **CSRF and origins.** Cookie-authenticated SSR forms (`/sign-in`, `/register`,
  `/consent`, `/account`, `/admin/panel`, `/sign-out`) use a random double-submit
  token (`gymlog_csrf`, HttpOnly/SameSite=Lax/Secure on HTTPS) compared in
  constant time. State-changing cookie-admin JSON requires `X-CSRF-Token` from
  `GET /admin/csrf`. Explicitly foreign `Origin` headers are rejected; an absent
  Origin is allowed for same-origin desktop webviews. Bearer APIs do not accept
  cookies and keep CORS/preflight protection instead of CSRF tokens.
- **Headers and cookies.** Every response gets CSP (`frame-ancestors 'none'`,
  no `form-action` because the consent redirect must reach the client),
  `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy`, `Cache-Control: no-store` and HSTS on HTTPS. Account and
  admin pages also send `X-Robots-Tag: noindex` and a robots meta tag. Better Auth session
  cookies are HttpOnly, SameSite=Lax and Secure on HTTPS; locale/CSRF cookies
  follow the same rules.
- **Audit and secrets.** Registrations and administrator actions are recorded in
  `admin_audit` (actor, action, target, optional detail, IP, time). Passwords,
  cookies, bootstrap tokens and OAuth tokens are never logged.

## Tests

```bash
npm run typecheck
npm test
```

Tests run in `@cloudflare/vitest-pool-workers` + Miniflare/D1: migrations,
bootstrap, OAuth discovery, the full PKCE flow, the API home page at `/`,
post-sign-in (`/account`, `next`, OAuth), existing cookie sessions, locale
priority and signed OAuth `lang`, approval-first registration (pending → direct
sign-in blocked → admin approval → sign-in works), `/account` auth and profile,
password change (wrong/right current password, CSRF, OAuth revocation, old/new
sign-in), account deletion (wrong password/email, last-admin guard, complete
cleanup, `deleted=1`), admin permanent deletion (normal-user 403, CSRF, exact
email, self guard, cleanup and audit), admin UI auth/CSRF, JSON admin CSRF,
soft-delete and restore with audit, D1 rate limits and `Retry-After`, security
headers, MCP tools, sync union, idempotency, user isolation, confirm token and
undo.
