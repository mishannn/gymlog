import { and, eq } from "drizzle-orm";
import type { GymlogDb } from "../db";
import { idempotencyKeys } from "../db/schema";
import { ToolError } from "../lib/errors";

export function requireRequestId(requestId: unknown): string {
  if (typeof requestId !== "string" || !requestId.trim()) {
    throw new ToolError("INVALID_INPUT", "request_id is required for any write tool.");
  }
  return requestId.trim();
}

/**
 * Serializes a write tool by (user_id, request_id). The HTTP database drivers
 * have no interactive transactions, so the unique primary key plus ON CONFLICT
 * is our lock: the
 * first writer stores the response, later callers replay it with
 * `duplicate: true`.
 */
export async function withIdempotency<T extends Record<string, unknown>>(
  db: GymlogDb,
  userId: string,
  requestId: string,
  tool: string,
  fn: () => Promise<T>,
): Promise<T & { duplicate?: boolean }> {
  const pending = "__pending__";
  const now = Date.now();

  const inserted = await db
    .insert(idempotencyKeys)
    .values({
      userId,
      requestId,
      tool,
      responseJson: pending,
      createdAt: now,
    })
    .onConflictDoNothing()
    .returning({ userId: idempotencyKeys.userId });

  if (!inserted.length) {
    const existing = await db
      .select()
      .from(idempotencyKeys)
      .where(and(eq(idempotencyKeys.userId, userId), eq(idempotencyKeys.requestId, requestId)))
      .limit(1);
    const row = existing[0];
    if (!row) throw new ToolError("INTERNAL", "Could not check request_id.");
    if (row.tool !== tool) {
      throw new ToolError(
        "DUPLICATE_REQUEST_MISMATCH",
        `request_id has already been used for ${row.tool}.`,
      );
    }
    if (row.responseJson === pending) {
      if (now - row.createdAt < 60_000) {
        throw new ToolError(
          "DUPLICATE_REQUEST_IN_PROGRESS",
          "A request with this request_id is already in progress. Try again later.",
        );
      }
      // A crashed worker left a stale reservation: take it over.
      await db
        .delete(idempotencyKeys)
        .where(and(eq(idempotencyKeys.userId, userId), eq(idempotencyKeys.requestId, requestId)));
      return withIdempotency(db, userId, requestId, tool, fn);
    }
    return { ...(JSON.parse(row.responseJson) as T), duplicate: true };
  }

  try {
    const result = await fn();
    await db
      .update(idempotencyKeys)
      .set({ responseJson: JSON.stringify(result) })
      .where(and(eq(idempotencyKeys.userId, userId), eq(idempotencyKeys.requestId, requestId)));
    return { ...result, duplicate: false };
  } catch (error) {
    // A failed write must be retryable with the same id.
    await db
      .delete(idempotencyKeys)
      .where(and(eq(idempotencyKeys.userId, userId), eq(idempotencyKeys.requestId, requestId)));
    throw error;
  }
}
