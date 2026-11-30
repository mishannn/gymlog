import { and, eq, isNull } from "drizzle-orm";
import type { GymlogDb } from "../db";
import { pendingActions } from "../db/schema";
import { ToolError } from "../lib/errors";

const TTL_MS = 5 * 60 * 1000;

export async function createDeleteWorkoutConfirm(
  db: GymlogDb,
  userId: string,
  workoutId: string,
) {
  const token = crypto.randomUUID();
  const now = Date.now();
  const expiresAt = now + TTL_MS;
  await db.insert(pendingActions).values({
    id: token,
    userId,
    action: "delete_workout",
    payloadJson: JSON.stringify({ workoutId }),
    expiresAt,
    consumedAt: null,
  });
  return { token, expiresAt };
}

export async function consumeConfirmToken(
  db: GymlogDb,
  userId: string,
  token: string,
  action: string,
) {
  const rows = await db
    .select()
    .from(pendingActions)
    .where(and(eq(pendingActions.id, token), eq(pendingActions.userId, userId)))
    .limit(1);
  const row = rows[0];
  if (!row || row.action !== action) {
    throw new ToolError("CONFIRM_INVALID", "Токен подтверждения недействителен.");
  }
  if (row.consumedAt) {
    throw new ToolError("CONFIRM_INVALID", "Токен подтверждения уже использован.");
  }
  if (row.expiresAt < Date.now()) {
    throw new ToolError("CONFIRM_EXPIRED", "Токен подтверждения истёк (TTL 5 минут).");
  }
  const consumed = await db
    .update(pendingActions)
    .set({ consumedAt: Date.now() })
    .where(and(eq(pendingActions.id, token), isNull(pendingActions.consumedAt)))
    .returning({ id: pendingActions.id });
  if (!consumed.length) {
    throw new ToolError("CONFIRM_INVALID", "Токен подтверждения уже использован.");
  }
  return JSON.parse(row.payloadJson) as { workoutId: string };
}
