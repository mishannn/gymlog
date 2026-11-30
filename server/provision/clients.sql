-- Провижининг OAuth-клиентов при деплое.
--
-- Админ-сессия для `POST /admin/oauth-clients` в CI недоступна, поэтому
-- предсозданные клиенты живут здесь. Файл идемпотентен: повторный прогон
-- обновляет известных клиентов и не трогает остальных. Запускается workflow
-- «Deploy API to Cloudflare» после миграций; локально —
-- `npx wrangler d1 execute gymlog --local --file=provision/clients.sql`.
--
-- `gymlog-agent` — публичный клиент с фиксированным callback хостингового
-- OpenCode. CIMD ему не подходит (redirect_uri задан явно), поэтому client_id
-- прописан в конфиге OpenCode (`oauth.client_id`).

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
   CAST(strftime('%s','now') AS INTEGER) * 1000, CAST(strftime('%s','now') AS INTEGER) * 1000)
ON CONFLICT(clientId) DO UPDATE SET
  name = excluded.name,
  redirectUris = excluded.redirectUris,
  scopes = excluded.scopes,
  updatedAt = excluded.updatedAt;

INSERT OR IGNORE INTO oauthClientResource (id, clientId, resourceId, createdAt)
VALUES
  ('link_gymlog_agent_mcp', 'gymlog-agent', 'https://gymlog-api.bxedi.workers.dev/mcp', CAST(strftime('%s','now') AS INTEGER) * 1000),
  ('link_gymlog_agent_api', 'gymlog-agent', 'https://gymlog-api.bxedi.workers.dev/api', CAST(strftime('%s','now') AS INTEGER) * 1000);

-- Клиент, который OpenCode зарегистрировал динамически 2026-11-30. Больше не
-- нужен: вместо него gymlog-agent с постоянным client_id. Таблицы токенов и
-- согласий ссылаются на oauthClient без ON DELETE CASCADE, поэтому чистим их
-- вручную и в правильном порядке.
DELETE FROM oauthAccessToken WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthRefreshToken WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthConsent WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthClientResource WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthClient WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
