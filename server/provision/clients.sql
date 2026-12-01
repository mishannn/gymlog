-- Провижининг OAuth-клиентов при деплое.
--
-- ВАЖНО: файл рассчитан только на продакшен-базу (workflow запускает его с
-- `--remote`). Для локальной разработки клиентов создавайте через
-- `POST /admin/oauth-clients` (см. server/README.md): URL ресурсов здесь
-- продакшенные, и локальный Worker их не примет.
--
-- Админ-сессия для `/admin/oauth-clients` в CI недоступна, поэтому клиенты с
-- фиксированным публичным callback живут здесь. CIMD-клиентам (Claude, ChatGPT,
-- Inspector, локальный OpenCode) ничего создавать не нужно.
--
-- Файл идемпотентен: повторный прогон обновляет известных клиентов и не
-- трогает остальных. `disabled` намеренно не перезаписывается: отзыв клиента —
-- это `disabled = 1` (здесь или через админку), а не удаление строки из файла.
-- При смене домена Worker обновите URL здесь и в `wrangler.jsonc` (`vars`).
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

-- Клиент, который OpenCode зарегистрировал динамически 2026-11-30. Больше не
-- нужен: вместо него gymlog-agent с постоянным client_id. Таблицы токенов и
-- согласий ссылаются на oauthClient без ON DELETE CASCADE, поэтому чистим их
-- вручную и в правильном порядке.
DELETE FROM oauthAccessToken WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthRefreshToken WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthConsent WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthClientResource WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
DELETE FROM oauthClient WHERE clientId = 'pUWbppcjiTYIAWvRkWGPqAWGaZBuwTBf';
