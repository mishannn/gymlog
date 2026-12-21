-- name: AdminListUsersWithApproval :many
SELECT "user".*, ua.status AS approval_status, ua.requested_at AS approval_requested_at,
       ua.reviewed_at AS approval_reviewed_at, ua.reviewed_by AS approval_reviewed_by,
       ua.note AS approval_note
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
ORDER BY "user"."createdAt" DESC
LIMIT $1;

-- name: AdminSearchUsersWithApproval :many
SELECT "user".*, ua.status AS approval_status, ua.requested_at AS approval_requested_at,
       ua.reviewed_at AS approval_reviewed_at, ua.reviewed_by AS approval_reviewed_by,
       ua.note AS approval_note
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
WHERE (LOWER("user".email) LIKE $1 OR LOWER("user".name) LIKE $2)
ORDER BY "user"."createdAt" DESC
LIMIT $3;
