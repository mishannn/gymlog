# Gymlog

AI-native workout and nutrition diary: log exercises, sets, meals and food items, track history, records and progress, and let Claude or ChatGPT work with the same data through the built-in MCP server. **App:** https://mishannn.github.io/gymlog/

## Product overview

Gymlog makes it easy to log strength workouts and meals without extra steps: pick a date, add exercises and sets or food items with an amount, and the app keeps both in one journal. Entries live in the browser, so the diary opens and works offline, and the data stays on the device.

The app is for people who bring their phone to the gym and want to see progress per exercise instead of keeping a spreadsheet. A catalog of 1,324 exercises with instructions and GIFs helps you find the right movement quickly; the coach suggests how to distribute training load, and CSV lets you bring over an old history.

The server is optional. Without it, Gymlog works as a local diary. If you need sync between devices or access from Claude/ChatGPT through MCP, add the separate Go backend in `backend/`: it stores a copy of the diary in PostgreSQL or SQLite and never replaces local data.

## Features

- **Fast workout logging.** Date, optional start and end times, a note, exercises and sets with weight and reps. An entry can be opened and edited later.
- **Unified catalog.** One **Catalog** item in the navigation opens tabs for **Exercises** and **Food**. The exercise tab has search in Russian and English, filters by muscle group and equipment, GIF animations and step-by-step instructions; Russian names follow gym usage (the Russian equivalents of "bench press", "Romanian deadlift" and "triceps pushdown").
- **Simple meal logging with calories and macros.** Breakfast, lunch, dinner or snack with date, optional time, note and items. Each item is one number in grams, milliliters or pieces; calories and macros (protein, fat, carbs) are calculated from the catalog when they are set, with totals on meal cards, the meal screen and the home summary. A new food item can be created directly from the meal picker and saved to the personal catalog.
- **Food catalog and nutrition values.** Search, create, rename and delete personal products and dishes. Calories and macros (protein, fat, carbs) are optional and stored per 100 g/ml for `g`/`ml`, or per piece for `pcs`; there is no cross-unit conversion. Deleted items disappear from the catalog and picker, while historical meals keep their name; changing the default unit never rewrites past entries.
- **History by month.** Workouts and meals share one journal, with filters for workouts and nutrition; you can jump back to view or edit an entry.
- **Progress and personal records.** Each exercise shows its best result and a chart across workouts. For weighted exercises the record is the heaviest weight lifted; for bodyweight exercises it is the highest number of reps.
- **Coach.** Load estimate across 11 muscle groups over the last 28 days, "Growth" and "Maintain" modes, up to three focus groups, and advice on volume, weight and recovery.
- **CSV import and export.** Export workouts and meals as separate CSV files. Workout import supports column mapping, exercise search with previews and a review step.
- **Custom exercises.** Add a personal exercise or hide an unwanted one from the dataset.
- **Demo history.** Settings can enable 8 workouts over 4 weeks so you can explore statistics and charts right away.
- **Sync and MCP.** OAuth sign-in, a copy of workouts, meals and the food catalog on the server, and access to the same diary from Claude/ChatGPT through MCP.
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
- "Log breakfast: 150 g cottage cheese and 2 eggs."
- "Create buckwheat in my food catalog, 343 kcal per 100 g, and add 180 g to lunch."
- "What did I eat yesterday, and how many calories was it?"
- "Delete the November 12 workout" — the agent first shows a preview and asks for confirmation.

### Connecting

1. **MCP server URL:** `https://gymlog.solamen.dev/mcp`.
2. **Sign-in.** OAuth 2.1, Authorization Code + PKCE. The `gymlog:read` and `gymlog:write` scopes are required; `offline_access` issues a refresh token so you do not have to sign in again when the access token expires. An access token lives for 1 hour. New accounts can register in the browser and become usable after administrator approval.
3. **Claude Code:**
   ```bash
   claude mcp add --transport http gymlog https://gymlog.solamen.dev/mcp
   ```
   After adding it, sign in through the link the client provides.
4. **Claude.ai and ChatGPT.** Dynamic client registration is not available, but the server advertises CIMD support (`client_id_metadata_document_supported: true`). Connectors that support CIMD (Claude.ai, ChatGPT and other MCP clients) connect by URL alone. Clients with a fixed callback that need a pre-registered `client_id` can get one from an admin through `POST /admin/oauth-clients` (see [backend/README.md](backend/README.md)), after which the URL and `client_id` are entered in the connector settings.

### Tools

The agent gets only diary operations, with no access to other users' data:

- read: `get_context`, `get_workout`, `list_workouts`, `get_exercise_history`, `get_week_summary`, `list_meals`, `get_meal`;
- exercise catalog: `get_exercise_facets`, `list_muscle_groups`, `list_equipment`, `list_exercise_categories`, `search_exercises`, `get_exercise`;
- workouts: `log_workout`, `append_sets`, `update_set`, `delete_set`, `create_custom_exercise`, `set_profile`;
- food catalog: `search_food_items`, `create_food_item`, `update_food_item`, `delete_food_item` (optional calories, per 100 g/ml or per piece);
- meals: `log_meal`, `update_meal`, `delete_meal`;
- deletion and undo: `delete_workout`, `delete_food_item`, `delete_meal`, `undo_last_change`.

### Security

- `delete_workout`, `delete_meal` and `delete_food_item` work in two steps: without a `confirm_token` they return a preview and a one-time token valid for 5 minutes. Workouts and meals are soft-deleted; deleting a food item removes it from the catalog and picker while past meals keep its name. An accidental "delete" does nothing without confirmation.
- `undo_last_change` reverts the last change made through MCP, including food catalog and meal changes.
- Every operation is tied to the user from the OAuth token. Before writing, the server checks ownership of workouts, sets, meals, meal items and food items; a foreign ID rejects the whole request.

## Workout details

**Workout.** Stored with a `YYYY-MM-DD` date, optional start and end times (`HH:mm`) and a note. Inside is an ordered list of exercises, each with its own sets. A set is a weight in kilograms and a number of reps. A workout can be created manually, opened from history and edited.

**Meals, nutrition values and food catalog.** A meal has a date, optional time (`HH:mm`), type (`breakfast`, `lunch`, `dinner`, `snack`), optional note and one or more items. An item stores a product/dish from the personal catalog, an amount and a unit (`g`, `ml`, `pcs`). A catalog item may have optional calories (kcal) and macros — protein, fat, carbs (g): per 100 g or 100 ml for `g`/`ml`, or per piece for `pcs`. Meal values are computed for items logged in the catalog default unit; amounts are not converted or summed across units, and there is no density conversion. If some items lack a value, its total is marked as approximate/incomplete. Creating a meal item can create a catalog item at the same time. Deleting a catalog item removes it from the catalog and picker; historical meals keep showing its name. MCP names the unit argument `unit` and defaults it to the item's `default_unit`; food tools accept `calories`, `protein`, `fat` and `carbs`, and meal responses include computed item values and totals with `_complete` flags.

**History.** Workouts and meals are grouped by month in one journal. Filter chips switch between all entries, workouts and nutrition. The list shows the date, optional time and totals at a glance; an entry opens for viewing and editing.

**Personal records.** For a weighted exercise the record is the maximum weight lifted; for a bodyweight exercise it is the maximum number of reps. A progress chart across workouts is shown next to the record.

**Coach.** Calculates load across 11 muscle groups over 28 days and takes profile settings into account: mode, experience, workouts per week and focus groups. In "Growth" mode focus groups get the maximum volume and the rest get a base volume; in "Maintain" mode volume is maintenance-level. The group list is sorted by priority: the groups that need load most come first.

**Offline and IndexedDB.** The interface reads data from Dexie on top of IndexedDB. The exercise catalog lives in `public/data/exercises.json` and is imported on first open; after that the diary needs no internet. Media (previews and GIFs) load from the jsDelivr CDN as you browse.

**CSV.** Export writes workouts (one row per set) and meals (one row per item) as separate files, with date, time, names, amounts, calculated meal-item calories and macros and technical IDs. The UTF-8 files with a BOM and `;` separator open in Excel without configuration. Workout import has three steps: column mapping, exercise-name matching (search with previews and manual choice) and a review before adding. Dates, times, decimal numbers with commas, Windows-1251 encoding and exports from other apps are supported; rows with errors are shown separately. Meal import is not part of this version.

**Sync.** After sign-in the app sends workouts, custom exercises, meals and the personal food catalog, and the server merges them by ID and `updatedAt`. If a workout, meal or meal item was deleted, the server marks it `deletedAt` (soft delete): deleted records do not come back from another device's stale copy and are not shown through MCP. Food items (including their optional calories and macros) are deleted with an internal tombstone so historical meals keep the name, and two devices creating the same normalized food name are merged to one catalog item with meal references remapped. Before writing, the server checks ownership: an ID belonging to someone else rejects the entire request instead of creating partial data. The backend must be upgraded before a frontend that syncs nutrition; local meals are kept if the server does not support them yet. Local diary data stays in Dexie; the server keeps a copy.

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
VITE_API_URL=https://your-api.example.com \
VITE_OAUTH_CLIENT_ID=gymlog-spa \
npm run build
```

**"Server address" setting.** In the app, open **Settings → Sync → Server address** and enter the API URL. This overrides the build-time address and takes effect after a page reload. Changing the server resets the sign-in, tokens and sync bookkeeping so data from one server does not go to another; local workouts in the browser remain. The "Reset" button restores the build-time address. Only HTTPS is accepted; HTTP is allowed for `localhost` and `127.0.0.1`; a username, password, query string or fragment in the address is not allowed.

### Server

The active backend is `backend/`: a Go server with a layered `internal/`
structure using chi, sqlc + `database/sql` (PostgreSQL via pgx, pure-Go
SQLite), goose migrations, Squirrel for dynamic filters, `golang-jwt`,
Argon2id and embedded templates/assets. See
[backend/README.md](backend/README.md) for the architecture, SQLC workflow,
setup, environment variables, CLI commands, seeding, OAuth clients, tests and
deployment. The short version requires Go 1.24+:

```bash
cd backend
cp .env.example .env          # DATABASE_URL, BETTER_AUTH_URL, secrets
go run . migrate
go run . seed
go run . provision-clients
go run . serve
```

After changing SQL queries or migrations, regenerate the typed data layer
with `sqlc generate` (`make generate`; install
`go install github.com/sqlc-dev/sqlc/cmd/sqlc@v1.29.0` once).

Set `BETTER_AUTH_URL`, `APP_ORIGIN`, `APP_HOME_URL`, `BETTER_AUTH_SECRET`,
`ADMIN_BOOTSTRAP_TOKEN` and `DATABASE_URL` (PostgreSQL is recommended for
production; SQLite works locally). After the first deployment, run the schema,
seed and provision commands against the production database, then bootstrap
the first administrator with `POST /admin/bootstrap`. The UI points at this
server through `VITE_API_URL` or **Settings → Sync → Server address**.

`backend/Dockerfile` builds a small non-root runtime image. Pushes that change
`backend/` run `.github/workflows/deploy-api.yml`: it runs the Go test suite and
`go vet`, then builds and pushes the image to GitHub Container Registry as
`ghcr.io/<owner>/<repo>` with `latest` and commit SHA tags. On `main` it then
asks Coolify to redeploy the configured resource (`POST /api/v1/deploy`) using
the `COOLIFY_URL` variable, `COOLIFY_API_TOKEN` and `COOLIFY_APP_UUID` secrets;
if any of them is missing, the step is skipped with a warning.

The backend keeps the existing table and column names (embedded goose
migrations are idempotent) and accepts legacy Better Auth scrypt password
hashes, upgrading them to Argon2id on the next successful sign-in.

### Accounts, admin panel and languages

- **Where to sign in.** Open the app at https://mishannn.github.io/gymlog/ and use **Settings → Sync → Sign in**. The app runs its own OAuth 2.1 + PKCE flow and stores bearer tokens; this is what enables sync. Opening the API host `https://gymlog.solamen.dev/` serves the API home page with an **Open Gymlog** link; it no longer redirects to the app.
- **Register and manage the account.** Registration also happens in the app's OAuth flow, but the pending account can be reviewed in the admin panel. `<BETTER_AUTH_URL>/sign-in` and `<BETTER_AUTH_URL>/register` remain available for the admin panel and MCP/OAuth clients. Registration needs an email, a name, a password of at least 8 characters and confirmation. The result is always generic for an existing address, so registration does not reveal whether an account exists. The new account is in the pending queue and cannot sign in — including through a direct `POST /api/auth/sign-in/email` — until an administrator approves it.
- **Form sign-in.** After a successful form login the server continues an OAuth query (`/api/auth/oauth2/authorize`) when one is present; otherwise it follows a safe local `next` (for example `/admin/panel`); otherwise it redirects to `/account`. `GET /sign-in` does the same for an existing cookie session when there is no OAuth query or `next`. The cookie session this creates covers `/account`, server-rendered pages and the admin panel, but it is separate from the SPA's bearer session: signing in on the API host does not by itself sign the app in or start sync.
- **Account page.** `/account` is a server-rendered, `noindex` page in the app's visual style with English/Russian and a language switch. Without a cookie session it redirects to `/sign-in?next=%2Faccount&lang=...`. It shows email, name, role, registration date and approval status, and allows changing the password (current + new + confirmation, CSRF, same-origin, rate limits by user/IP). A change verifies the current password, stores the new hash, rotates the session cookie and revokes all OAuth access/refresh tokens and consents so the SPA and MCP clients reauthorize. Account deletion requires the current password and typing the email; the last active administrator must additionally confirm a warning that nobody will be left to approve registrations. The server signs out, atomically deletes workouts, sets, workout exercises, meals, meal items, food items, custom exercises, aliases, profile, idempotency keys, pending actions, MCP audit, approval, sessions, accounts, OAuth tokens and consents, and the user row, then redirects to `/sign-in?deleted=1&lang=...`. The server cannot delete the local copy in the browser: the danger zone and the sign-in message say to clear it in the app under **Settings → Reset**. The SPA exposes this page from **Settings → Account & security** whenever sync is configured: signed-in users see their email and **Manage account**, while signed-out users are prompted to sign in and the link redirects through `/sign-in?next=/account`. Admin navigation also links **My account**. There is no SPA `/account` route.
- **Admin panel.** `/admin/panel` is server-rendered and available only to `role=admin`. Sign in at `<BETTER_AUTH_URL>/sign-in?next=/admin/panel`, or open `/admin/panel`, which redirects there. It has a dashboard with counters and the registration queue, user search and statuses (pending/active/rejected/banned/admin), approve/reject, ban/unban and role changes (the last active admin and your own account are protected), permanent deletion behind an exact-email confirmation (self-deletion and the last active admin are refused; the same cleanup as `/account` runs and `user.delete` is audited), workout search by email/date/id, exercise and set details, soft-delete/restore, and an audit log. Sign-out is a CSRF-protected form.
- **JSON admin API.** `/admin/users`, `/admin/oauth-clients` and `/admin/seed-exercises` remain available. Because they use the session cookie, every unsafe request also needs a CSRF token: `GET /admin/csrf` returns `{ "token": ... }` and sets the matching cookie, then send it as `X-CSRF-Token`. Bearer APIs (`/api/sync`, `/mcp`) do not use cookies and keep their existing CORS/token model without CSRF tokens.
- **Languages.** Sign-in, registration, consent, account and admin pages are available in English and Russian. The SPA passes its current `lang=ru|en` into the OAuth authorize request; the server picks an explicit `lang` (query/form), then the saved cookie, then `Accept-Language` (Russian if it wins by quality, otherwise English), and persists the choice in a cookie. `<html lang>` follows the page language.
- **Protection.** Neon-backed rate limiting covers `/sign-in`, `/register`, `/api/auth/sign-in/*`, `/api/auth/sign-up/*`, `/api/auth/oauth2/token`, `/api/auth/spa/refresh`, `/api/auth/spa/exchange`, `/admin/bootstrap` and the password-change/deletion actions on `/account` (by user id and IP): 5 attempts/failures per 15 minutes, 10 per hour and 20 per day per IP (login also by an HMAC of the email), escalating to 15 minutes, 1 hour and 24 hours with `Retry-After`. Successful login clears the keys. SSR and cookie-admin forms use double-submit CSRF, all pages send CSP, frame, nosniff, referrer, permissions, no-store and HTTPS-only HSTS headers, account/admin pages are `noindex`, cookies are HttpOnly/SameSite=Lax/Secure on HTTPS, and admin/registration/account actions are audited without passwords or tokens.

The MCP URL of your own server: `<BETTER_AUTH_URL>/mcp`, for example `https://gymlog.solamen.dev/mcp`.

### Connecting the UI to your server

1. Deploy the API and note its public URL.
2. Create an OAuth client with your UI's callback. For this app in production that is `https://mishannn.github.io/gymlog/oauth/callback`, locally `http://localhost:5173/oauth/callback`. The client is public, uses Authorization Code + PKCE, with the `gymlog:read` and `gymlog:write` scopes (plus `offline_access` for a refresh token).
3. Build the UI with `VITE_API_URL` and `VITE_OAUTH_CLIENT_ID`, or enter the server address in the settings of an already built app — the latter needs no rebuild and changes only the API address.
4. Open settings, save the address, reload the page and sign in.

Limitation: `client_id` is set at build time through `VITE_OAUTH_CLIENT_ID`, defaulting to `gymlog-spa`. The "Server address" setting changes only the API address and does not change `client_id`. If an admin issued a different `client_id`, rebuild the UI with the required `VITE_OAUTH_CLIENT_ID`; changing the address in settings alone is not enough.

## Licenses

- **Project code:** MIT, see [LICENSE](./LICENSE).
- **Data and instructions:** [hasaneyldrm/exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset), MIT license.
- **Media (previews and GIFs):** © [Gym visual](https://gymvisual.com/), provided in the dataset with attribution and restrictions. Keep the attribution when deploying publicly and respect Gym visual's terms. Media links are collected in `src/lib/labels.ts` (`MEDIA_BASE`), so they can be moved to your own hosting.
