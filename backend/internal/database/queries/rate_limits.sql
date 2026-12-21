-- name: GetRateLimitByKey :one
SELECT * FROM rate_limits WHERE "key" = $1 LIMIT 1;

-- name: InsertRateLimit :exec
INSERT INTO rate_limits ("key", attempts15, window15_start, attempts60, window60_start,
  attempts1440, window1440_start, blocked_until, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);

-- name: UpdateRateLimitAttempts :exec
UPDATE rate_limits
SET attempts15 = $2, window15_start = $3, attempts60 = $4, window60_start = $5,
    attempts1440 = $6, window1440_start = $7, updated_at = $8
WHERE "key" = $1;

-- name: ExtendRateLimitBlockedUntil :exec
UPDATE rate_limits SET blocked_until = $2 WHERE "key" = $1 AND blocked_until < $2;

-- name: DeleteRateLimitByKey :exec
DELETE FROM rate_limits WHERE "key" = $1;
