-- name: InsertMcpAudit :exec
INSERT INTO mcp_audit (id, user_id, client_id, tool, args_json, result_summary, before_json, after_json, created_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);

-- name: GetLastMcpAuditForUndo :one
SELECT * FROM mcp_audit
WHERE user_id = $1 AND tool <> $2
  AND (result_summary IS NULL OR result_summary <> $3)
ORDER BY created_at DESC
LIMIT 1;

-- name: MarkMcpAuditUndone :exec
UPDATE mcp_audit SET result_summary = $2 WHERE id = $1;

-- name: DeleteMcpAuditForUser :exec
DELETE FROM mcp_audit WHERE user_id = $1;

-- name: GetSetSnapshotForUser :one
SELECT s.* FROM sets s
JOIN workouts w ON w.id = s.workout_id
WHERE s.id = $1 AND w.user_id = $2
LIMIT 1;

-- name: InsertAdminAudit :exec
INSERT INTO admin_audit (id, actor_user_id, action, target_type, target_id, detail_json, ip_address, created_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: ListAdminAudits :many
SELECT aa.id, aa.actor_user_id, aa.action, aa.target_type, aa.target_id,
       aa.detail_json, aa.ip_address, aa.created_at, u.email AS actor_email
FROM admin_audit aa
LEFT JOIN "user" u ON u.id = aa.actor_user_id
ORDER BY aa.created_at DESC
LIMIT $1;

-- name: ListAdminAuditsForTarget :many
SELECT aa.id, aa.actor_user_id, aa.action, aa.target_type, aa.target_id,
       aa.detail_json, aa.ip_address, aa.created_at, u.email AS actor_email
FROM admin_audit aa
LEFT JOIN "user" u ON u.id = aa.actor_user_id
WHERE aa.target_type = $1 AND aa.target_id = $2
ORDER BY aa.created_at DESC
LIMIT $3;

-- name: ScrubAdminAuditForUser :exec
UPDATE admin_audit
SET actor_user_id = NULL, target_id = NULL, detail_json = NULL, ip_address = NULL
WHERE actor_user_id = $1 OR (target_type = $2 AND target_id = $1);

-- name: GetAdminWorkout :one
SELECT w.id, w.user_id, w.date, w.start_time, w.end_time, w.note, w.created_at,
       w.updated_at, w.deleted_at, w.source, u.email AS user_email, u.name AS user_name
FROM workouts w
LEFT JOIN "user" u ON w.user_id = u.id
WHERE w.id = $1
LIMIT 1;

-- name: ListAdminWorkoutEntries :many
SELECT we.id, we.exercise_id, e.name_en, e.name_ru, we.position
FROM workout_exercises we
JOIN exercises e ON e.id = we.exercise_id
WHERE we.workout_id = $1
ORDER BY we.position;

-- name: ListSetsForAdminByWorkoutID :many
SELECT * FROM sets WHERE workout_id = $1 ORDER BY exercise_id, position;
