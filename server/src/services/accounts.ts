import { and, count, eq, like } from "drizzle-orm";
import { getAuth } from "../auth";
import { createDb, type GymlogDb } from "../db";
import {
  oauthAccessToken,
  oauthConsent,
  oauthRefreshToken,
  session,
  user,
} from "../db/auth-schema";
import { userApproval } from "../db/schema";
import type { Env } from "../env";

export interface NewUserInput {
  email: string;
  name: string;
  password: string;
  role?: "admin" | "user";
}

/** Administrator-created accounts skip the approval queue. */
export async function createApprovedUser(env: Env, input: NewUserInput, reviewerId?: string | null) {
  const auth = getAuth(env);
  const created = await auth.api.createUser({
    body: {
      email: input.email,
      password: input.password,
      name: input.name,
      role: input.role ?? "user",
    },
  });
  const userId = created.user.id;
  const now = Date.now();
  const db = createDb(env.DB ?? env.DATABASE_URL);
  await db
    .update(user)
    .set({ banned: false, banReason: null, banExpires: null, updatedAt: new Date(now) })
    .where(eq(user.id, userId));
  await db
    .insert(userApproval)
    .values({
      userId,
      status: "approved",
      requestedAt: now,
      reviewedAt: now,
      reviewedBy: reviewerId ?? null,
    })
    .onConflictDoUpdate({
      target: userApproval.userId,
      set: { status: "approved", reviewedAt: now, reviewedBy: reviewerId ?? null },
    });
  return created.user;
}

/** Approve a registration: the approval row is written before the unban. */
export async function approveUser(env: Env, userId: string, reviewerId: string) {
  const db = createDb(env.DB ?? env.DATABASE_URL);
  const now = Date.now();
  await db
    .insert(userApproval)
    .values({
      userId,
      status: "approved",
      requestedAt: now,
      reviewedAt: now,
      reviewedBy: reviewerId,
    })
    .onConflictDoUpdate({
      target: userApproval.userId,
      set: { status: "approved", reviewedAt: now, reviewedBy: reviewerId },
    });
  await db
    .update(user)
    .set({ banned: false, banReason: null, banExpires: null, updatedAt: new Date(now) })
    .where(eq(user.id, userId));
}

export async function rejectUser(env: Env, userId: string, reviewerId: string, note?: string) {
  const db = createDb(env.DB ?? env.DATABASE_URL);
  const now = Date.now();
  await db
    .insert(userApproval)
    .values({
      userId,
      status: "rejected",
      requestedAt: now,
      reviewedAt: now,
      reviewedBy: reviewerId,
      note: note ?? null,
    })
    .onConflictDoUpdate({
      target: userApproval.userId,
      set: {
        status: "rejected",
        reviewedAt: now,
        reviewedBy: reviewerId,
        ...(note ? { note } : {}),
      },
    });
  await db
    .update(user)
    .set({
      banned: true,
      banReason: "Registration rejected.",
      banExpires: null,
      updatedAt: new Date(now),
    })
    .where(eq(user.id, userId));
  await revokeUserAccess(db, userId);
}

export async function countActiveAdmins(db: GymlogDb) {
  const rows = await db
    .select({ value: count() })
    .from(user)
    .where(and(like(user.role, "%admin%"), eq(user.banned, false)));
  return Number(rows[0]?.value ?? 0);
}

/**
 * A password change keeps the current session but invalidates every SPA/MCP
 * grant. Clients must run OAuth again so a stolen refresh token cannot
 * outlive the password reset.
 */
export async function revokeUserOAuthGrants(db: GymlogDb, userId: string) {
  await db.delete(oauthAccessToken).where(eq(oauthAccessToken.userId, userId));
  await db.delete(oauthRefreshToken).where(eq(oauthRefreshToken.userId, userId));
  await db.delete(oauthConsent).where(eq(oauthConsent.userId, userId));
}

/** Sessions and every OAuth grant must die together with the account state. */
export async function revokeUserAccess(db: GymlogDb, userId: string) {
  await db.delete(session).where(eq(session.userId, userId));
  await revokeUserOAuthGrants(db, userId);
}
