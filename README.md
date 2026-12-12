# Gymlog

AI-native workout diary: log exercises, sets, weight and reps, track history, records and progress, and let Claude or ChatGPT work with the same data through the built-in MCP server. **App:** https://mishannn.github.io/gymlog/

## Product overview

Gymlog makes it easy to log strength workouts without extra steps: pick a date, add exercises and sets, and the app calculates volume, then shows history and records. Entries live in the browser, so the diary opens and works offline, and the data stays on the device.

The app is for people who bring their phone to the gym and want to see progress per exercise instead of keeping a spreadsheet. A catalog of 1,324 exercises with instructions and GIFs helps you find the right movement quickly; the coach suggests how to distribute training load, and CSV lets you bring over an old history.

The server is optional. Without it, Gymlog works as a local diary. If you need sync between devices or access from Claude/ChatGPT through MCP, add the separate backend — now a Python/FastAPI service deployed on FastAPI Cloud: it stores a copy of the diary and never replaces local data.

## Features

- **Fast workout logging.** Date, optional start and end times, a note, exercises and sets with weight and reps. An entry can be opened and edited later.
- **Catalog of 1,324 exercises.** Search in Russian and English, filters by muscle group and equipment, GIF animations and step-by-step instructions. Russian names follow gym usage (the Russian equivalents of "bench press", "Romanian deadlift" and "triceps pushdown").
- **History by month.** Every workout with its date, time and totals; you can jump back from history to view or edit an entry.
- **Progress and personal records.** Each exercise shows its best result and a chart across workouts. For weighted exercises the record is the heaviest weight lifted; for bodyweight exercises it is the highest number of reps.
- **Coach.** Load estimate across 11 muscle groups over the last 28 days, "Growth" and "Maintain" modes, up to three focus groups, and advice on volume, weight and recovery.
- **CSV import and export.** Export the full history and import from another app: column mapping, exercise search with previews, and a review step before adding.
- **Custom exercises.** Add a personal exercise or hide an unwanted one from the dataset.
- **Demo history.** Settings can enable 8 workouts over 4 weeks so you can explore statistics and charts right away.
- **Sync and MCP.** OAuth sign-in, a copy of workouts in Neon PostgreSQL, and access to the same diary from Claude/ChatGPT through MCP.
- **Account & security.** A server-rendered `/account` page for the profile, password change and permanent account deletion, linked from Settings when sync is signed in. Password changes revoke OAuth grants; deleting the last active administrator needs an explicit warning confirmation. The server cannot erase the local copy in the browser — use **Settings → Reset**.
- **Languages, themes and mobile UI.** English and Russian UI. By default the app follows the system language and falls back to English; a manual choice is saved in the browser. Light, dark and system themes; bottom navigation on phones, a sidebar on desktop; large controls made for use at the gym.

## Screenshots

<img src="docs/screenshots/light-home.png" alt="Gymlog home page" width="720">

*Home: recent workouts and a quick shortcut to logging.*

<img src="docs/screenshots/light-workout.png" alt="Workout screen" width="720">

*Workout: exercises, sets, weight and reps.*

<img src="docs/screenshots/light-settings.png" alt="Gymlog settings" width="720">

*Settings: theme, server address, sync and data.*

<img src="docs/screenshots/dark-home.png" alt="Home page in the dark theme" width="720">

*Home in the dark theme.*

The theme can be switched: **Light** / **Dark** / **System**. The default is light.

The language can be switched in **Settings → Language**: **System** / **English** / **Russian**. The default is the system language; if it is neither English nor Russian, English is used. A manual choice is saved in this browser.

## MCP

The MCP server gives Claude, ChatGPT and other MCP clients access to the same diary that syncs with the app. You do not have to switch to the browser:

- "Log today's bench press 80 × 8, 80 × 8 and 77.5 × 7."
- "Add 3 sets of 10 pull-ups to the December 1 workout."
- "What did I do this week, and how many sets went to my back?"
- "Show my squat history and my record."
- "Find dumbbell exercises for triceps."
- "Delete the November 12 workout" — the agent first shows a preview and asks for confirmation.

### Connecting

1. **MCP server URL:** `https://gymlog-api.fastapicloud.dev/mcp`.
2. **Sign-in.** OAuth 2.1, Authorization Code + PKCE. The `gymlog:read` and `gymlog:write` scopes are required; `offline_access` issues a refresh token so you do not have to sign in again when the access token expires. An access token lives for 1 hour. New accounts can register in the browser and become usable after administrator approval.
3. **Claude Code:**
   ```bash
   claude mcp add --transport http gymlog https://gymlog-api.fastapicloud.dev/mcp
   ```
   After adding it, sign in through the link the client provides.
4. **Claude.ai and ChatGPT.** Dynamic client registration is not available. If the connector supports CIMD, entering the URL is enough. Clients with a fixed callback need a `client_id`: an admin creates one through `POST /admin/oauth-clients` (see [backend/README.md](backend/README.md)), after which the URL and `client_id` are entered in the connector settings.

### Tools

The agent gets only diary operations, with no access to other users' data:

- read: `get_context`, `get_workout`, `list_workouts`, `get_exercise_history`, `get_week_summary`;
- catalog: `get_exercise_facets`, `list_muscle_groups`, `list_equipment`, `list_exercise_categories`, `search_exercises`, `get_exercise`;
- write: `log_workout`, `append_sets`, `update_set`, `delete_set`, `create_custom_exercise`, `set_profile`;
- deletion and undo: `delete_workout`, `undo_last_change`.

### Security

- `delete_workout` works in two steps: without a `confirm_token` it returns a preview and a one-time token valid for 5 minutes, and it deletes only with that token. An accidental "delete" does nothing without confirmation.
- `undo_last_change` reverts the last change made through MCP.
- Every operation is tied to the user from the OAuth token. Before writing, the server checks the owner of the workout and set; a foreign ID rejects the whole request.

## Workout details

**Workout.** Stored with a `YYYY-MM-DD` date, optional start and end times (`HH:mm`) and a note. Inside is an ordered list of exercises, each with its own sets. A set is a weight in kilograms and a number of reps. A workout can be created manually, opened from history and edited.

**History.** Workouts are grouped by month. The list shows the date, the optional time range and totals at a glance; an entry opens for viewing and editing.

**Personal records.** For a weighted exercise the record is the maximum weight lifted; for a bodyweight exercise it is the maximum number of reps. A progress chart across workouts is shown next to the record.

**Coach.** Calculates load across 11 muscle groups over 28 days and takes profile settings into account: mode, experience, workouts per week and focus groups. In "Growth" mode focus groups get the maximum volume and the rest get a base volume; in "Maintain" mode volume is maintenance-level. The group list is sorted by priority: the groups that need load most come first.

**Offline and IndexedDB.** The interface reads data from Dexie on top of IndexedDB. The exercise catalog lives in `public/data/exercises.json` and is imported on first open; after that the diary needs no internet. Media (previews and GIFs) load from the jsDelivr CDN as you browse.

**CSV.** Export writes all workouts: one row per set, with date, time, exercise, weight, reps, note and technical IDs for an exact re-import. The UTF-8 file with a BOM and `;` separator opens in Excel without configuration. Import has three steps: column mapping, exercise-name matching (search with previews and manual choice) and a review before adding. Dates, times, decimal numbers with commas, Windows-1251 encoding and exports from other apps are supported; rows with errors are shown separately.

**Sync.** After sign-in the app sends the full set of workouts, and the server merges it with the data it already has by ID, without conflict dialogs. If a workout or set was deleted, the server marks it `deletedAt` (soft delete): deleted items do not come back from another device's stale copy and are not shown through MCP. Before writing, the server checks ownership: a workout or set ID belonging to someone else rejects the entire request instead of creating partial data. Local workouts stay in Dexie; the server keeps a copy.

## Self-hosting

### UI

You need Node.js 22+ and npm.

```bash
npm install
npm run dev
```

The dev server serves the app from the root at `http://localhost:5173/`. Production build:

```bash
npm run build
npm run preview
```

`npm run build` runs type checking and builds `dist/`. The production build uses the `/gymlog/` base path (that is how GitHub Pages serves it), so `npm run preview` opens at `http://localhost:4173/gymlog/`. If you serve the app from a domain root, change `base` in `vite.config.ts`. For static hosting, upload the contents of `dist/` and configure an SPA fallback to `index.html`; on GitHub Pages the build copies `index.html` to `404.html`.

Build variables:

| Variable | Purpose |
| --- | --- |
| `VITE_API_URL` | Default API URL. If unset, the production build starts in local mode until an address is entered in settings. |
| `VITE_OAUTH_CLIENT_ID` | Public OAuth `client_id` of the app. Defaults to `gymlog-spa`. |
| `VITE_SYNC_ENABLED` | `false` disables sync and OAuth entirely in the build. |

Example build with sync enabled:

```bash
VITE_API_URL=https://gymlog-api.fastapicloud.dev \
VITE_OAUTH_CLIENT_ID=gymlog-spa \
npm run build
```

**"Server address" setting.** In the app, open **Settings → Sync → Server address** and enter the API URL. This overrides the build-time address and takes effect after a page reload. Changing the server resets the sign-in, tokens and sync bookkeeping so data from one server does not go to another; local workouts in the browser remain. The "Reset" button restores the build-time address. Only HTTPS is accepted; HTTP is allowed for `localhost` and `127.0.0.1`; a username, password, query string or fragment in the address is not allowed.

### Server

The active backend is `backend/`: FastAPI, SQLAlchemy 2, Alembic, PostgreSQL and
the official Python MCP SDK, deployed on FastAPI Cloud. See
[backend/README.md](backend/README.md) for setup, environment variables,
migrations, seeding, OAuth clients, tests and deployment. The short version:

```bash
cd backend
uv sync
cp .env.example .env          # DATABASE_URL, BETTER_AUTH_URL, secrets
uv run alembic upgrade head
uv run python scripts/seed.py
uv run fastapi dev
```

```bash
cd backend
uv run fastapi login
uv run fastapi deploy
```

`BETTER_AUTH_URL` can be omitted on FastAPI Cloud (it uses
`FASTAPI_PUBLIC_URL`). Set `APP_ORIGIN`, `APP_HOME_URL`, `BETTER_AUTH_SECRET`
and `ADMIN_BOOTSTRAP_TOKEN`; connect Neon in the FastAPI Cloud dashboard (it
sets `DATABASE_URL`) or set the URL yourself. After the first deploy, run
`alembic upgrade head`, `scripts/seed.py` and `scripts/provision_clients.py`
against the production database, then bootstrap the first administrator with
`POST /admin/bootstrap`. The UI points at this server through `VITE_API_URL`
or **Settings → Sync → Server address**.

Pushes that change `backend/` run
`.github/workflows/deploy-api-python.yml`: it installs dependencies, runs the
pytest suite, applies Alembic migrations, provisions OAuth clients and deploys
with `fastapi deploy`. The `seed` workflow-dispatch input re-uploads the
catalog.

The Python backend keeps the previous table and column names, accepts legacy
Better Auth scrypt password hashes and upgrades them on the next sign-in, so
the existing Neon database can be reused. Old browser sessions and OAuth
refresh tokens are not reusable; users and MCP/SPA clients sign in once after
the switch.

#### Previous Cloudflare Worker (legacy)

The previous backend lives in `server/`: Cloudflare Workers, Neon PostgreSQL, Hono, Drizzle ORM, Better Auth and the MCP SDK. It is kept for reference; the Python backend above is the active implementation. You need Node.js 22+, a Neon database, a Cloudflare account and Wrangler (installed with the dependencies in `server/`).

Local run:

```bash
cd server
npm install
cp .dev.vars.example .dev.vars
# set auth secrets and both Neon connection strings
npm run db:migrate
npm run seed
npm run dev
```

`DATABASE_URL` is the pooled Neon URL used by the Worker; `DATABASE_URL_UNPOOLED` is the direct URL used by migrations and seeding. Tests use in-memory PGlite and need no Neon database.

The Worker starts at `http://localhost:8787`, MCP at `/mcp`, the sync API at `/api`. `.dev.vars.example` also contains local `BETTER_AUTH_URL=http://localhost:8787`, `APP_ORIGIN=http://localhost:5173` and `APP_HOME_URL=http://localhost:5173/`. The MCP and sync resources are derived from `BETTER_AUTH_URL`. The Worker root always serves the API home page with an **Open Gymlog** link; a successful form sign-in without an OAuth query or `next` goes to `/account`. `APP_HOME_URL` is used for links only.

For production:

1. Create a Neon project and database. Copy the pooled connection string (`-pooler` host) and the direct connection string.
2. Set `BETTER_AUTH_URL` (the public URL of the Worker), `APP_ORIGIN` (the UI origin) and `APP_HOME_URL` (the public URL of the app, including its path, e.g. `https://mishannn.github.io/gymlog/`) in `server/wrangler.jsonc`. `APP_ORIGIN` is used for CORS and Better Auth trusted origins; `APP_HOME_URL` supplies **Open Gymlog** links. The Worker root always serves the API home page, and form sign-in without OAuth/`next` goes to `/account`.
3. Put both Neon URLs in `server/.dev.vars` and store the runtime secrets:
   ```bash
   cd server
   npx wrangler secret put BETTER_AUTH_SECRET
   npx wrangler secret put ADMIN_BOOTSTRAP_TOKEN
   npx wrangler secret put DATABASE_URL        # pooled Neon URL
   ```
4. Apply migrations and deploy:
   ```bash
   npm run db:migrate
   npx wrangler deploy
   ```
5. Provision OAuth clients and, when needed, the exercise catalog:
   ```bash
   npm run provision:clients
   npm run seed
   ```
6. Create the first administrator with the bootstrap token. Public registration is handled by the Worker: a new account is created as **pending**, an administrator approves it in the web panel, and only then can the user sign in or obtain an OAuth token. The admin panel is at `<BETTER_AUTH_URL>/admin/panel` (`/admin` redirects there). A client is created with `POST /admin/oauth-clients` using the `clientId`, `name` and `redirectUris` fields; the SPA client is public and uses PKCE. Ready-made clients `gymlog-spa` and `gymlog-agent` live in `server/scripts/provision-clients.ts`.
7. Re-upload the exercise catalog when needed: `npm run seed` or GitHub Actions → "Deploy API to Cloudflare" → `seed=true`.

### Accounts, admin panel and languages

- **Where to sign in.** Open the app at https://mishannn.github.io/gymlog/ and use **Settings → Sync → Sign in**. The app runs its own OAuth 2.1 + PKCE flow and stores bearer tokens; this is what enables sync. Opening the API host `https://gymlog-api.fastapicloud.dev/` serves the API home page with an **Open Gymlog** link; it no longer redirects to the app.
- **Register and manage the account.** Registration also happens in the app's OAuth flow, but the pending account can be reviewed in the Worker panel. `<BETTER_AUTH_URL>/sign-in` and `<BETTER_AUTH_URL>/register` remain available for the admin panel and MCP/OAuth clients. Registration needs an email, a name, a password of at least 8 characters and confirmation. The result is always generic for an existing address, so registration does not reveal whether an account exists. The new account is in the pending queue and cannot sign in — including through a direct `POST /api/auth/sign-in/email` — until an administrator approves it.
- **Worker form sign-in.** After a successful form login the Worker continues an OAuth query (`/api/auth/oauth2/authorize`) when one is present; otherwise it follows a safe local `next` (for example `/admin/panel`); otherwise it redirects to `/account`. `GET /sign-in` does the same for an existing cookie session when there is no OAuth query or `next`. The cookie session this creates covers `/account`, server-rendered pages and the admin panel, but it is separate from the SPA's bearer session: signing in on the API host does not by itself sign the app in or start sync.
- **Account page.** `/account` is a server-rendered, `noindex` page in the app's visual style with English/Russian and a language switch. Without a cookie session it redirects to `/sign-in?next=%2Faccount&lang=...`. It shows email, name, role, registration date and approval status, and allows changing the password (current + new + confirmation, CSRF, same-origin, rate limits by user/IP). A change calls Better Auth `change-password` with a sensitive session and `revokeOtherSessions: true`, keeps the new session cookie, then revokes all OAuth access/refresh tokens and consents so the SPA and MCP clients reauthorize. Account deletion requires the current password and typing the email; the last active administrator must additionally confirm a warning that nobody will be left to approve registrations. The Worker signs out, atomically deletes workouts, sets, workout exercises, custom exercises, aliases, profile, idempotency keys, pending actions, MCP audit, approval, sessions, accounts, OAuth tokens and consents, and the user row, then redirects to `/sign-in?deleted=1&lang=...`. The server cannot delete the local copy in the browser: the danger zone and the sign-in message say to clear it in the app under **Settings → Reset**. The SPA exposes this page from **Settings → Account & security** whenever sync is configured: signed-in users see their email and **Manage account**, while signed-out users are prompted to sign in and the link redirects through `/sign-in?next=/account`. Admin navigation also links **My account**. There is no SPA `/account` route.
- **Admin panel.** `/admin/panel` is server-rendered and available only to `role=admin`. Sign in at `<BETTER_AUTH_URL>/sign-in?next=/admin/panel`, or open `/admin/panel`, which redirects there. It has a dashboard with counters and the registration queue, user search and statuses (pending/active/rejected/banned/admin), approve/reject, ban/unban and role changes (the last active admin and your own account are protected), permanent deletion behind an exact-email confirmation (self-deletion and the last active admin are refused; the same cleanup as `/account` runs and `user.delete` is audited), workout search by email/date/id, exercise and set details, soft-delete/restore, and an audit log. Sign-out is a CSRF-protected form.
- **JSON admin API.** `/admin/users`, `/admin/oauth-clients` and `/admin/seed-exercises` remain available. Because they use the Better Auth session cookie, every unsafe request also needs a CSRF token: `GET /admin/csrf` returns `{ "token": ... }` and sets the matching cookie, then send it as `X-CSRF-Token`. Bearer APIs (`/api/sync`, `/mcp`) do not use cookies and keep their existing CORS/token model without CSRF tokens.
- **Languages.** Sign-in, registration, consent, account and admin pages are available in English and Russian. The SPA passes its current `lang=ru|en` into the OAuth authorize request; the Worker picks an explicit `lang` (query/form), then the saved cookie, then `Accept-Language` (Russian if it wins by quality, otherwise English), and persists the choice in a cookie. `<html lang>` follows the page language.
- **Protection.** Neon-backed rate limiting covers `/sign-in`, `/register`, `/api/auth/sign-in/*`, `/api/auth/sign-up/*`, `/api/auth/oauth2/token`, `/api/auth/spa/refresh`, `/api/auth/spa/exchange`, `/admin/bootstrap` and the password-change/deletion actions on `/account` (by user id and IP): 5 attempts/failures per 15 minutes, 10 per hour and 20 per day per IP (login also by an HMAC of the email), escalating to 15 minutes, 1 hour and 24 hours with `Retry-After`. Successful login clears the keys. SSR and cookie-admin forms use double-submit CSRF, all pages send CSP, frame, nosniff, referrer, permissions, no-store and HTTPS-only HSTS headers, account/admin pages are `noindex`, cookies are HttpOnly/SameSite=Lax/Secure on HTTPS, and admin/registration/account actions are audited without passwords or tokens.

Deployment can be automated. The `.github/workflows/deploy-api.yml` workflow runs on a push to `main` with changes under `server/`, and performs typecheck, tests, Neon migrations, OAuth client provisioning and `wrangler deploy`. It needs the `CLOUDFLARE_API_TOKEN`, `DATABASE_URL` and `DATABASE_URL_UNPOOLED` secrets plus the `CLOUDFLARE_ACCOUNT_ID` variable.

The MCP URL of your own server: `<BETTER_AUTH_URL>/mcp`, for example `https://gymlog-api.fastapicloud.dev/mcp`.

### Connecting the UI to your server

1. Deploy the API and note the Worker's public URL.
2. Create an OAuth client with your UI's callback. For this app in production that is `https://<your-domain>/gymlog/oauth/callback`, locally `http://localhost:5173/oauth/callback`; if the UI is served from the root, the path is `/oauth/callback`. The client is public, uses Authorization Code + PKCE, with the `gymlog:read` and `gymlog:write` scopes (plus `offline_access` for a refresh token).
3. Build the UI with `VITE_API_URL` and `VITE_OAUTH_CLIENT_ID`, or enter the server address in the settings of an already built app — the latter needs no rebuild and changes only the API address.
4. Open settings, save the address, reload the page and sign in.

Limitation: `client_id` is set at build time through `VITE_OAUTH_CLIENT_ID`, defaulting to `gymlog-spa`. The "Server address" setting changes only the API address and does not change `client_id`. If an admin issued a different `client_id`, rebuild the UI with the required `VITE_OAUTH_CLIENT_ID`; changing the address in settings alone is not enough.

## Licenses

- **Project code:** MIT, see [LICENSE](./LICENSE).
- **Data and instructions:** [hasaneyldrm/exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset), MIT license.
- **Media (previews and GIFs):** © [Gym visual](https://gymvisual.com/), provided in the dataset with attribution and restrictions. Keep the attribution when deploying publicly and respect Gym visual's terms. Media links are collected in `src/lib/labels.ts` (`MEDIA_BASE`), so they can be moved to your own hosting.
