-- name: InsertPendingAction :exec
INSERT INTO pending_actions (id, user_id, action, payload_json, expires_at)
VALUES ($1, $2, $3, $4, $5);

-- name: GetPendingAction :one
SELECT * FROM pending_actions WHERE id = $1 AND user_id = $2 LIMIT 1;

-- name: ConsumePendingAction :execrows
UPDATE pending_actions SET consumed_at = $3
WHERE id = $1 AND user_id = $2 AND consumed_at IS NULL;

-- name: DeletePendingActionsForUser :exec
DELETE FROM pending_actions WHERE user_id = $1;
