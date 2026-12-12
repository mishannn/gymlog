import { eq, inArray, sql } from "drizzle-orm";
import { runAtomic } from "../db";
import {
  account,
  oauthAccessToken,
  oauthConsent,
  oauthRefreshToken,
  session,
  user,
} from "../db/auth-schema";
import {
  adminAudit,
  exerciseAliases,
  exerciseSecondaryMuscleGroups,
  exercises,
  idempotencyKeys,
  mcpAudit,
  pendingActions,
  sets,
  userApproval,
  userProfiles,
  workoutExercises,
  workouts,
} from "../db/schema";
import type { Env } from "../env";

export type UserDeletionAudit = {
  actorUserId: string;
  action: "account.delete" | "user.delete";
  ipAddress?: string | null;
};

/**
 * Permanently removes an account and every row that belongs to it.
 *
 * The whole cleanup runs in one database transaction (`runAtomic`): a failure
 * leaves both the account and the audit log untouched. Older audit rows that
 * point at the user or were written by the user lose their identifiers and
 * detail first, so an email from `registration.pending` cannot outlive the
 * account. The new deletion audit row never contains the email, password or any
 * token. The user's local browser copy is outside the Worker's reach and has to
 * be cleared in the app (Settings → Reset).
 */
export async function deleteUserData(
  env: Pick<Env, "DB">,
  userId: string,
  audit: UserDeletionAudit,
) {
  const db = env.DB;
  if (!db) throw new Error("Database is not configured.");
  const now = Date.now();
  const workoutIds = sql`(SELECT ${workouts.id} FROM ${workouts} WHERE ${workouts.userId} = ${userId})`;
  const exerciseIds = sql`(SELECT ${exercises.id} FROM ${exercises} WHERE ${exercises.ownerId} = ${userId})`;

  await runAtomic(db, (tx) => [
    tx.delete(sets).where(inArray(sets.workoutId, workoutIds)),
    tx.delete(workoutExercises).where(inArray(workoutExercises.workoutId, workoutIds)),
    tx.delete(workouts).where(eq(workouts.userId, userId)),
    tx
      .delete(exerciseAliases)
      .where(
        sql`${exerciseAliases.userId} = ${userId} OR ${exerciseAliases.exerciseId} IN ${exerciseIds}`,
      ),
    tx
      .delete(exerciseSecondaryMuscleGroups)
      .where(inArray(exerciseSecondaryMuscleGroups.exerciseId, exerciseIds)),
    tx.delete(exercises).where(eq(exercises.ownerId, userId)),
    tx.delete(userProfiles).where(eq(userProfiles.userId, userId)),
    tx.delete(idempotencyKeys).where(eq(idempotencyKeys.userId, userId)),
    tx.delete(pendingActions).where(eq(pendingActions.userId, userId)),
    tx.delete(mcpAudit).where(eq(mcpAudit.userId, userId)),
    tx.delete(userApproval).where(eq(userApproval.userId, userId)),
    tx.delete(oauthAccessToken).where(eq(oauthAccessToken.userId, userId)),
    tx.delete(oauthRefreshToken).where(eq(oauthRefreshToken.userId, userId)),
    tx.delete(oauthConsent).where(eq(oauthConsent.userId, userId)),
    tx.delete(session).where(eq(session.userId, userId)),
    tx.delete(account).where(eq(account.userId, userId)),
    tx
      .update(adminAudit)
      .set({
        actorUserId: null,
        targetId: null,
        detailJson: null,
        ipAddress: null,
      })
      .where(
        sql`${adminAudit.actorUserId} = ${userId} OR (${adminAudit.targetType} = 'user' AND ${adminAudit.targetId} = ${userId})`,
      ),
    tx.insert(adminAudit).values({
      id: crypto.randomUUID(),
      actorUserId: audit.actorUserId,
      action: audit.action,
      targetType: "user",
      targetId: userId,
      detailJson: null,
      ipAddress: audit.ipAddress ?? null,
      createdAt: now,
    }),
    tx.delete(user).where(eq(user.id, userId)),
  ]);
}
