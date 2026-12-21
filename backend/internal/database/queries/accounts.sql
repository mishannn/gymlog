-- name: GetUserByEmail :one
SELECT * FROM "user" WHERE lower(email) = $1 LIMIT 1;

-- name: GetUserByID :one
SELECT * FROM "user" WHERE id = $1 LIMIT 1;

-- name: CountUsers :one
SELECT COUNT(*) FROM "user";

-- name: CountActiveUsers :one
SELECT COUNT(*) FROM "user" WHERE banned = FALSE;

-- name: CountActiveAdmins :one
SELECT COUNT(*) FROM "user" WHERE role LIKE '%admin%' AND banned = FALSE;

-- name: InsertUser :exec
INSERT INTO "user" (id, name, email, "emailVerified", image, "createdAt", "updatedAt", role, banned, "banReason", "banExpires")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11);

-- name: UpdateUserRole :exec
UPDATE "user" SET role = $2, "updatedAt" = $3 WHERE id = $1;

-- name: BanUser :exec
UPDATE "user" SET banned = TRUE, "banReason" = $2, "banExpires" = NULL, "updatedAt" = $3 WHERE id = $1;

-- name: UnbanUser :exec
UPDATE "user" SET banned = FALSE, "banReason" = NULL, "banExpires" = NULL, "updatedAt" = $2 WHERE id = $1;

-- name: DeleteUserByID :exec
DELETE FROM "user" WHERE id = $1;

-- name: GetAuthAccountByUser :one
SELECT * FROM account WHERE "userId" = $1 AND "providerId" = 'credential' LIMIT 1;

-- name: InsertAuthAccount :exec
INSERT INTO account (id, "accountId", "providerId", "userId", password, "createdAt", "updatedAt")
VALUES ($1, $2, $3, $4, $5, $6, $7);

-- name: UpdateAuthAccountPassword :exec
UPDATE account SET password = $2, "updatedAt" = $3 WHERE id = $1;

-- name: DeleteAuthAccountsForUser :exec
DELETE FROM account WHERE "userId" = $1;

-- name: GetSessionByToken :one
SELECT * FROM session WHERE token = $1 LIMIT 1;

-- name: InsertSession :exec
INSERT INTO session (id, "expiresAt", token, "createdAt", "updatedAt", "ipAddress", "userAgent", "userId")
VALUES ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: DeleteSessionByID :exec
DELETE FROM session WHERE id = $1;

-- name: DeleteSessionByToken :exec
DELETE FROM session WHERE token = $1;

-- name: DeleteUserSessions :exec
DELETE FROM session WHERE "userId" = $1;

-- name: DeleteUserSessionsExcept :exec
DELETE FROM session WHERE "userId" = $1 AND id <> $2;

-- name: GetApprovalByUserID :one
SELECT * FROM user_approval WHERE user_id = $1 LIMIT 1;

-- name: InsertApproval :exec
INSERT INTO user_approval (user_id, status, requested_at, reviewed_at, reviewed_by, note)
VALUES ($1, $2, $3, $4, $5, $6);

-- name: UpdateApproval :exec
UPDATE user_approval SET status = $2, reviewed_at = $3, reviewed_by = $4 WHERE user_id = $1;

-- name: UpdateApprovalRejected :exec
UPDATE user_approval
SET status = 'rejected', reviewed_at = $2, reviewed_by = $3,
    note = COALESCE(NULLIF($4, ''), note)
WHERE user_id = $1;

-- name: DeleteApprovalByUserID :exec
DELETE FROM user_approval WHERE user_id = $1;

-- name: ListUsersWithApproval :many
SELECT "user".*, ua.status AS approval_status, ua.requested_at AS approval_requested_at,
       ua.reviewed_at AS approval_reviewed_at, ua.reviewed_by AS approval_reviewed_by,
       ua.note AS approval_note
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
ORDER BY "user"."createdAt" DESC;

-- name: SearchUsersWithApproval :many
SELECT "user".*, ua.status AS approval_status, ua.requested_at AS approval_requested_at,
       ua.reviewed_at AS approval_reviewed_at, ua.reviewed_by AS approval_reviewed_by,
       ua.note AS approval_note
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
WHERE (LOWER("user".email) LIKE $1 OR LOWER("user".name) LIKE $2)
ORDER BY "user"."createdAt" DESC
LIMIT $3;

-- name: GetUserWithApproval :one
SELECT "user".*, ua.status AS approval_status, ua.requested_at AS approval_requested_at,
       ua.reviewed_at AS approval_reviewed_at, ua.reviewed_by AS approval_reviewed_by,
       ua.note AS approval_note
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
WHERE "user".id = $1 LIMIT 1;

-- name: ListPendingUsersWithApproval :many
SELECT "user".*, ua.status AS approval_status, ua.requested_at AS approval_requested_at,
       ua.reviewed_at AS approval_reviewed_at, ua.reviewed_by AS approval_reviewed_by,
       ua.note AS approval_note
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
WHERE (ua.status = 'pending' OR (ua.user_id IS NULL AND "user".banned = TRUE AND "user"."banReason" = $1))
ORDER BY "user"."createdAt" DESC
LIMIT $2;

-- name: CountPendingUsers :one
SELECT COUNT(*)
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
WHERE (ua.status = 'pending' OR (ua.user_id IS NULL AND "user".banned = TRUE AND "user"."banReason" = $1));

-- name: CountBannedUsers :one
SELECT COUNT(*)
FROM "user" LEFT JOIN user_approval ua ON ua.user_id = "user".id
WHERE "user".banned = TRUE
  AND (ua.status IS NULL OR ua.status = 'approved')
  AND "user"."banReason" <> $1;
