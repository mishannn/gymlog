# Gymlog server — progress

## Current phase

Phase 6/6: implementation, tests, docs, browser E2E and production deployment are complete. Real Claude/ChatGPT connector handshakes are the only thing left to confirm with the owner.

## Status

- [x] Scaffold `server/` (Hono, D1, Drizzle, Wrangler, TS strict).
- [x] Better Auth 1.7.29 with `admin`, `jwt`, `mcp`, `cimd`; public sign-up disabled.
- [x] D1 migrations: domain (`0000_domain.sql`) + Better Auth (`0001_better_auth.sql`).
- [x] Catalog seed: 1324 exercises, 11 muscle groups, 28 equipment, 10 categories, 19 targets.
- [x] Admin API: bootstrap, users, roles/ban, seed endpoint, pre-registered OAuth clients.
- [x] OAuth discovery, consent, login, PKCE SPA exchange + refresh.
- [x] MCP server `/mcp` (stateless, tools only) with read/write scopes and 403 challenge.
- [x] MCP read tools + write tools + idempotency + audit/undo + confirm token.
- [x] Sync API `GET/POST /api/sync` (full-state union, LWW edits, tombstones in SPA, per-account owner marker).
- [x] SPA OAuth PKCE + Dexie union + status UI (`synced`/`syncing`/`offline`/`error`/`signed-out`).
- [x] Automated tests: 45 tests (unit + Miniflare/D1 integration).
- [x] Docs `server/README.md`, `docs/mcp.md`, `docs/sync.md`, root README.
- [x] Package manager: npm (`package-lock.json`), no pnpm/corepack.
- [x] Production: D1 `gymlog` created, migrations + seed applied, secrets set,
  Worker `gymlog-api` deployed, admin account bootstrapped, OAuth client
  `gymlog-spa` registered, GH Pages vars set and site redeployed.
- [x] CI: `.github/workflows/deploy-api.yml` (tests → D1 migrations → deploy).

## Verification performed

### Automated

```bash
cd server
npm run typecheck   # passes
npm test        # 3 files, 45 tests, passes
cd ..
npm run typecheck         # passes
npm run build             # passes
```

Integration coverage includes bootstrap → user creation → sign-in, OAuth discovery,
full PKCE + consent + token, MCP `tools/list`, facets (11/28/10/19), search by
id and Russian label, `log_workout`, duplicate `request_id`, week summary,
exercise history with `label_ru`, cross-user isolation, ambiguous exercise,
expired confirm token, delete + undo, sync union, set edit without duplicates,
date/time LWW, foreign workout id → 409, note merge, repeat-push idempotency,
custom exercise versions and edits, deleted custom exercise hide,
insufficient-scope 403, ban revokes refresh tokens, consent frame protection,
SPA refresh route, API protected-resource metadata, CORS preflight, closed
dynamic registration with an admin-created OpenCode client.

### Browser E2E (local, Playwright)

- `localhost:5173/settings` → «Войти» → Worker `/sign-in` → `/consent` → SPA
  `/oauth/callback` → status «Синхронизировано».
- Initial sync pulled the MCP-created workout into the SPA.
- Created a local workout and set (80×5) in the UI; it appeared in D1.
- Switched the browser offline, edited the set to 90, status «Нет сети»;
  reconnected → status «Синхронизировано», D1 weight 90.
- Edited the note offline; server merged notes with `---`.
- Deleted the workout locally; sync did not delete it on the server
  (`deleted_at` null) and the union did not resurrect it in the SPA (tombstone).

### Manual HTTP

- Discovery endpoints, `POST /mcp` without token → 401 with RFC 9728 metadata.
- Admin bootstrap / create user / role / ban / unban.
- Pre-registered SPA client `gymlog-spa`.
- Token with `resource=<API_RESOURCE>` → `GET /api/sync` 200.
- Token with `resource=<MCP_RESOURCE>` → tools.
- `npm run seed` local: 1324 exercises, 27 aliases, 2295 secondary links.

## Key decisions

1. **Two audiences, one provider.** `mcp()` adds the MCP resource; `API_RESOURCE`
   is declared in `resources`. Better Auth issues a JWT only when the OAuth
   request carries `resource=…`; otherwise the token is opaque. SPA and MCP
   clients must send `resource`.
2. **Auth schema generation.** `@better-auth/cli` has no 1.7.x npm release.
   `scripts/generate-auth.ts` uses the public `getAuthTables()` API to emit
   `migrations/0001_better_auth.sql`; this is the same schema the CLI prints.
3. **CIMD transport on Workers.** Workers cannot pin DNS like the Node
   transport. `fetchClientMetadataResource` enforces HTTPS, no
   credentials/fragments/redirects and public hostnames; documented limitation.
4. **D1 limits.** No interactive transactions. Idempotency uses the
   `(user_id, request_id)` primary key; every multi-row insert is chunked below
   100 bound variables; every `inArray` is chunked to 50.
5. **Timestamps.** Domain tables store integer epoch ms, matching the SPA.
   Better Auth tables use `integer({ mode: "timestamp_ms" })`.
6. **Sync contract.** `WorkoutBundle` carries workout scalars, entries
   (client-generated `id` optional) and sets (client id required). Server returns
   the full union including tombstones and `ExerciseRef` in every workout
   exercise.
7. **Deterministic conflict ids.** A colliding set (same id, different values)
   and a renamed custom exercise get a deterministic UUID derived from
   user/workout/name/values, so repeated pushes are idempotent.
8. **Deletes.** Sync never deletes. SPA keeps local workout/set tombstones so
   union cannot resurrect local deletes. Server delete is explicit (MCP) and
   soft.

## Commands

```bash
cd server
npm install
npm run typecheck
npm exec wrangler d1 migrations apply gymlog --local
npm run seed              # local
npm run seed:remote       # remote
npm exec wrangler dev --port 8787
npm test
npm run deploy
```

Local `.dev.vars` (not committed) mirrors `.dev.vars.example`.

## Local endpoints / test accounts

- API: `http://localhost:8787`; MCP `http://localhost:8787/mcp`.
- SPA dev: `http://localhost:5173`; callback `/oauth/callback`.
- SPA client `gymlog-spa` (public, PKCE). Provision with
  `POST /admin/oauth-clients`.
- Local admin `admin@example.com`; regular user `user@example.com`. Пароли
  задаются при bootstrap/создании пользователя (local D1 only).
- Bootstrap token — значение `ADMIN_BOOTSTRAP_TOKEN` из локального `.dev.vars`.

## Known limitations

- No Cloudflare credentials/production host here: `wrangler d1 create`,
  `wrangler secret put`, `wrangler deploy`, real Claude/ChatGPT connectors and
  GH Pages production build with `VITE_API_URL` must be run by the owner.
- CIMD DNS pinning is weaker on Workers than the Node transport.
- Sync does not synchronize deletes; local tombstones are browser-local.
- `removeExerciseFromWorkout` can leave an empty server-side entry (sync does
  not delete entries).
- Better Auth CLI 1.7 is unavailable; auth SQL is generated through the public
  schema API instead.

## File ownership

- Backend: `server/src/**`, `server/migrations/**`, `server/scripts/**`, `server/test/**`.
- Frontend sync: `src/lib/sync/**`, `src/pages/OAuthCallbackPage.tsx`,
  `src/components/SyncStatus.tsx`, small edits to `src/App.tsx`,
  `src/components/AppShell.tsx`, `src/pages/SettingsPage.tsx`, `src/lib/repo.ts`.
- Docs: `server/README.md`, `server/docs/mcp.md`, `server/docs/sync.md`, root `README.md`.

## Handoff

- Phase: complete, including production.
- Done: Worker `gymlog-api` on `https://gymlog-api.bxedi.workers.dev`, D1
  `gymlog` with migrations + seeded catalog, secrets, admin account, OAuth
  client `gymlog-spa`, GH Pages build with `VITE_API_URL`, CI deploy workflow.
- Next: owner-side Claude / ChatGPT connector handshake; optional custom domain.
- Decisions: see “Key decisions”.
- Blocked: nothing on the code side.
- Commands: see above.
- Files: see above.
