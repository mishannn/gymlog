-- name: GetJWKByID :one
SELECT * FROM jwks WHERE id = $1 LIMIT 1;

-- name: InsertJWKIgnoreConflict :exec
INSERT INTO jwks (id, "publicKey", "privateKey", "createdAt", "expiresAt", alg, crv)
VALUES ($1, $2, $3, $4, $5, $6, $7)
ON CONFLICT DO NOTHING;

-- name: GetOAuthClientByClientID :one
SELECT * FROM "oauthClient" WHERE "clientId" = $1 LIMIT 1;

-- name: ListOAuthClients :many
SELECT * FROM "oauthClient" ORDER BY "createdAt" ASC;

-- name: InsertOAuthClient :exec
INSERT INTO "oauthClient" (id, "clientId", "clientDiscoveryId", disabled, "skipConsent",
  scopes, "createdAt", "updatedAt", name, "redirectUris", "tokenEndpointAuthMethod",
  "applicationType", "grantTypes", "responseTypes", "requirePKCE")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15);

-- name: InsertOAuthClientIgnoreConflict :exec
INSERT INTO "oauthClient" (id, "clientId", "clientDiscoveryId", disabled, "skipConsent",
  scopes, "createdAt", "updatedAt", name, "redirectUris", "tokenEndpointAuthMethod",
  "applicationType", "grantTypes", "responseTypes", "requirePKCE")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15)
ON CONFLICT ("clientId") DO NOTHING;

-- name: UpdateOAuthClient :exec
UPDATE "oauthClient"
SET name = $2, "redirectUris" = $3, scopes = $4, "updatedAt" = $5
WHERE "clientId" = $1;

-- name: UpdateOAuthClientCIMD :exec
UPDATE "oauthClient"
SET name = $2, "redirectUris" = $3, scopes = $4, "grantTypes" = $5,
    "responseTypes" = $6, "updatedAt" = $7
WHERE "clientId" = $1;

-- name: GetOAuthResourceByIdentifier :one
SELECT * FROM "oauthResource" WHERE identifier = $1 LIMIT 1;

-- name: InsertOAuthResource :exec
INSERT INTO "oauthResource" (id, identifier, name, "accessTokenTtl", "refreshTokenTtl",
  "allowedScopes", disabled, "createdAt", "updatedAt", "policyVersion")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10);

-- name: UpdateOAuthResourceProvision :exec
UPDATE "oauthResource"
SET name = $2, "accessTokenTtl" = $3, "refreshTokenTtl" = $4,
    "allowedScopes" = $5, "policyVersion" = $6, "updatedAt" = $7
WHERE identifier = $1;

-- name: GetOAuthClientResource :one
SELECT * FROM "oauthClientResource" WHERE "clientId" = $1 AND "resourceId" = $2 LIMIT 1;

-- name: InsertOAuthClientResource :exec
INSERT INTO "oauthClientResource" (id, "clientId", "resourceId", "createdAt")
VALUES ($1, $2, $3, $4);

-- name: InsertOAuthAccessToken :exec
INSERT INTO "oauthAccessToken" (id, token, "clientId", "sessionId", "userId",
  "authorizationCodeId", resources, "refreshId", "expiresAt", "createdAt", scopes)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11);

-- name: GetOAuthAccessTokenByID :one
SELECT * FROM "oauthAccessToken" WHERE id = $1 LIMIT 1;

-- name: RevokeOAuthAccessToken :exec
UPDATE "oauthAccessToken" SET revoked = $2 WHERE id = $1;

-- name: DeleteOAuthAccessTokensForUser :exec
DELETE FROM "oauthAccessToken" WHERE "userId" = $1;

-- name: InsertOAuthRefreshToken :exec
INSERT INTO "oauthRefreshToken" (id, token, "clientId", "sessionId", "userId",
  "authorizationCodeId", resources, "expiresAt", "createdAt", scopes)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10);

-- name: GetOAuthRefreshTokenByToken :one
SELECT * FROM "oauthRefreshToken" WHERE token = $1 LIMIT 1;

-- name: RotateOAuthRefreshToken :exec
UPDATE "oauthRefreshToken"
SET revoked = $2, "rotatedAt" = $3, "rotationReplayResponse" = $4, "rotationReplayExpiresAt" = $5
WHERE id = $1;

-- name: RevokeOAuthRefreshToken :exec
UPDATE "oauthRefreshToken" SET revoked = $2 WHERE id = $1;

-- name: DeleteOAuthRefreshTokensForUser :exec
DELETE FROM "oauthRefreshToken" WHERE "userId" = $1;

-- name: InsertOAuthConsent :exec
INSERT INTO "oauthConsent" (id, "clientId", "userId", scopes, resources, "createdAt", "updatedAt")
VALUES ($1, $2, $3, $4, $5, $6, $7);

-- name: ListOAuthConsents :many
SELECT * FROM "oauthConsent" WHERE "userId" = $1 AND "clientId" = $2;

-- name: UpdateOAuthConsent :exec
UPDATE "oauthConsent" SET scopes = $2, resources = $3, "updatedAt" = $4 WHERE id = $1;

-- name: DeleteOAuthConsentsForUser :exec
DELETE FROM "oauthConsent" WHERE "userId" = $1;

-- name: InsertAuthorizationCode :exec
INSERT INTO oauth_authorization_codes (id, "clientId", "userId", "sessionId", "redirectUri",
  scopes, resources, "codeChallenge", "codeChallengeMethod", "expiresAt", "createdAt")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11);

-- name: GetAuthorizationCode :one
SELECT * FROM oauth_authorization_codes WHERE id = $1 LIMIT 1;

-- name: ConsumeAuthorizationCode :exec
UPDATE oauth_authorization_codes SET "consumedAt" = $2 WHERE id = $1;

-- name: DeleteAuthorizationCodesForUser :exec
DELETE FROM oauth_authorization_codes WHERE "userId" = $1;
