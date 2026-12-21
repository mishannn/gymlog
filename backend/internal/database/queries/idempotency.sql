-- name: GetIdempotencyKey :one
SELECT * FROM idempotency_keys WHERE user_id = $1 AND request_id = $2 LIMIT 1;

-- name: InsertIdempotencyKeyIgnoreConflict :exec
INSERT INTO idempotency_keys (user_id, request_id, tool, response_json, created_at)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT DO NOTHING;

-- name: UpdateIdempotencyKeyResponse :exec
UPDATE idempotency_keys SET response_json = $3
WHERE user_id = $1 AND request_id = $2;

-- name: DeleteIdempotencyKey :exec
DELETE FROM idempotency_keys WHERE user_id = $1 AND request_id = $2;

-- name: DeleteIdempotencyKeysForUser :exec
DELETE FROM idempotency_keys WHERE user_id = $1;
