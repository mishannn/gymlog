import type { Env } from "../env";

export type UserDeletionAudit = {
  actorUserId: string;
  action: "account.delete" | "user.delete";
  ipAddress?: string | null;
};

/**
 * Permanently removes an account and every row that belongs to it.
 *
 * D1 runs a batch in one implicit transaction, so a failure leaves both the
 * account and the audit log untouched. Older audit rows that point at the user
 * or were written by the user lose their identifiers and detail first, so an
 * email from `registration.pending` cannot outlive the account. The new
 * deletion audit row never contains the email, password or any token. The
 * user's local browser copy is outside the Worker's reach and has to be cleared
 * in the app (Settings → Reset).
 */
export async function deleteUserData(
  env: Pick<Env, "DB">,
  userId: string,
  audit: UserDeletionAudit,
) {
  const db = env.DB;
  const now = Date.now();
  const statements = [
    db
      .prepare(
        "DELETE FROM sets WHERE workout_id IN (SELECT id FROM workouts WHERE user_id = ?)",
      )
      .bind(userId),
    db
      .prepare(
        "DELETE FROM workout_exercises WHERE workout_id IN (SELECT id FROM workouts WHERE user_id = ?)",
      )
      .bind(userId),
    db.prepare("DELETE FROM workouts WHERE user_id = ?").bind(userId),
    db
      .prepare(
        "DELETE FROM exercise_aliases WHERE user_id = ? OR exercise_id IN (SELECT id FROM exercises WHERE owner_id = ?)",
      )
      .bind(userId, userId),
    db
      .prepare(
        "DELETE FROM exercise_secondary_muscle_groups WHERE exercise_id IN (SELECT id FROM exercises WHERE owner_id = ?)",
      )
      .bind(userId),
    db.prepare("DELETE FROM exercises WHERE owner_id = ?").bind(userId),
    db.prepare("DELETE FROM user_profiles WHERE user_id = ?").bind(userId),
    db.prepare("DELETE FROM idempotency_keys WHERE user_id = ?").bind(userId),
    db.prepare("DELETE FROM pending_actions WHERE user_id = ?").bind(userId),
    db.prepare("DELETE FROM mcp_audit WHERE user_id = ?").bind(userId),
    db.prepare("DELETE FROM user_approval WHERE user_id = ?").bind(userId),
    db.prepare("DELETE FROM oauthAccessToken WHERE userId = ?").bind(userId),
    db.prepare("DELETE FROM oauthRefreshToken WHERE userId = ?").bind(userId),
    db.prepare("DELETE FROM oauthConsent WHERE userId = ?").bind(userId),
    db.prepare("DELETE FROM session WHERE userId = ?").bind(userId),
    db.prepare("DELETE FROM account WHERE userId = ?").bind(userId),
    db
      .prepare(
        `UPDATE admin_audit
         SET actor_user_id = NULL,
             target_id = NULL,
             detail_json = NULL,
             ip_address = NULL
         WHERE actor_user_id = ? OR (target_type = 'user' AND target_id = ?)`,
      )
      .bind(userId, userId),
    db
      .prepare(
        `INSERT INTO admin_audit (
           id, actor_user_id, action, target_type, target_id,
           detail_json, ip_address, created_at
         ) VALUES (?, ?, ?, 'user', ?, NULL, ?, ?)`,
      )
      .bind(
        crypto.randomUUID(),
        audit.actorUserId,
        audit.action,
        userId,
        audit.ipAddress ?? null,
        now,
      ),
    db.prepare("DELETE FROM user WHERE id = ?").bind(userId),
  ];
  await db.batch(statements);
}
