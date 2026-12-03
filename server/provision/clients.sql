-- OAuth client provisioning at deploy time.
--
-- IMPORTANT: this file targets the production database only (the workflow runs
-- it with `--remote`). For local development, create clients through
-- `POST /admin/oauth-clients` (see server/README.md): the resource URLs here are
-- production URLs and a local Worker will reject them.
--
-- An admin session for `/admin/oauth-clients` is not available in CI, so clients
-- with a fixed public callback live here. CIMD clients (Claude, ChatGPT,
-- Inspector, local OpenCode) do not need one.
--
-- The file is idempotent: re-running it updates known clients and leaves the
-- others alone. `disabled` is intentionally not overwritten: revoking a client
-- means `disabled = 1` (here or through the admin API), not deleting its row.
-- When the Worker domain changes, update the URLs here and in `wrangler.jsonc`
-- (`vars`).
--
-- `gymlog-agent` is a public client with the fixed callback of the hosted
-- OpenCode. CIMD does not fit it (redirect_uri is explicit), so its client_id
-- is set in the OpenCode config (`oauth.client_id`).

INSERT OR IGNORE INTO oauthResource
  (id, identifier, name, accessTokenTtl, refreshTokenTtl, allowedScopes, disabled, policyVersion, createdAt, updatedAt)
VALUES
  ('res_gymlog_mcp', 'https://gymlog-api.bxedi.workers.dev/mcp', 'Gymlog MCP', 3600, 2592000, '["gymlog:read","gymlog:write"]', 0, 1, CAST(strftime('%s','now') AS INTEGER) * 1000, CAST(strftime('%s','now') AS INTEGER) * 1000),
  ('res_gymlog_api', 'https://gymlog-api.bxedi.workers.dev/api', 'Gymlog sync API', 3600, 2592000, '["gymlog:read","gymlog:write"]', 0, 1, CAST(strftime('%s','now') AS INTEGER) * 1000, CAST(strftime('%s','now') AS INTEGER) * 1000);

INSERT INTO oauthClient
  (id, clientId, clientSecret, disabled, scopes, clientCredentialsScopes, name, redirectUris,
   tokenEndpointAuthMethod, applicationType, grantTypes, responseTypes, requirePKCE, createdAt, updatedAt)
VALUES
  ('client_gymlog_agent', 'gymlog-agent', NULL, 0,
   '["openid","profile","email","offline_access","gymlog:read","gymlog:write"]', '[]',
   'Gymlog Agent', '["https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"]',
   'none', 'web', '["authorization_code","refresh_token"]', '["code"]', 1,
   CAST(strftime('%s','now') AS INTEGER) * 1000, CAST(strftime('%s','now') AS INTEGER) * 1000),
  ('client_gymlog_spa', 'gymlog-spa', NULL, 0,
   '["openid","profile","email","offline_access","gymlog:read","gymlog:write"]', '[]',
   'Gymlog SPA',
   '["https://mishannn.github.io/gymlog/oauth/callback","http://localhost:5173/oauth/callback"]',
   'none', 'web', '["authorization_code","refresh_token"]', '["code"]', 1,
   CAST(strftime('%s','now') AS INTEGER) * 1000, CAST(strftime('%s','now') AS INTEGER) * 1000)
ON CONFLICT(clientId) DO UPDATE SET
  name = excluded.name,
  redirectUris = excluded.redirectUris,
  scopes = excluded.scopes,
  updatedAt = excluded.updatedAt;

INSERT OR IGNORE INTO oauthClientResource (id, clientId, resourceId, createdAt)
VALUES
  ('link_gymlog_agent_mcp', 'gymlog-agent', 'https://gymlog-api.bxedi.workers.dev/mcp', CAST(strftime('%s','now') AS INTEGER) * 1000),
  ('link_gymlog_agent_api', 'gymlog-agent', 'https://gymlog-api.bxedi.workers.dev/api', CAST(strftime('%s','now') AS INTEGER) * 1000),
  ('link_gymlog_spa_mcp', 'gymlog-spa', 'https://gymlog-api.bxedi.workers.dev/mcp', CAST(strftime('%s','now') AS INTEGER) * 1000),
  ('link_gymlog_spa_api', 'gymlog-spa', 'https://gymlog-api.bxedi.workers.dev/api', CAST(strftime('%s','now') AS INTEGER) * 1000);
