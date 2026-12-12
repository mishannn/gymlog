import { inArray, sql } from "drizzle-orm";
import type { GymlogDb } from "../db";
import { rateLimits } from "../db/schema";

const MINUTE = 60 * 1000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/**
 * Three nested windows with escalating lockouts:
 *   5 attempts/failures / 15 min  -> 15 min lock
 *  10 attempts/failures / 1 hour -> 1 hour lock
 *  20 attempts/failures / 24 hours -> 24 hours lock
 * Successful authentication deletes both the IP and identifier keys.
 */
export const RATE_LIMIT_WINDOWS = {
  short: { ms: 15 * MINUTE, max: 5, lockMs: 15 * MINUTE },
  medium: { ms: HOUR, max: 10, lockMs: HOUR },
  long: { ms: DAY, max: 20, lockMs: DAY },
} as const;

interface RateLimitRow {
  attempts15: number;
  attempts60: number;
  attempts1440: number;
  blockedUntil: number;
}

function lockDuration(row: Pick<RateLimitRow, "attempts15" | "attempts60" | "attempts1440">) {
  if (row.attempts1440 >= RATE_LIMIT_WINDOWS.long.max) return RATE_LIMIT_WINDOWS.long.lockMs;
  if (row.attempts60 >= RATE_LIMIT_WINDOWS.medium.max) return RATE_LIMIT_WINDOWS.medium.lockMs;
  if (row.attempts15 >= RATE_LIMIT_WINDOWS.short.max) return RATE_LIMIT_WINDOWS.short.lockMs;
  return 0;
}

export async function checkRateLimit(db: GymlogDb, keys: string[], now = Date.now()) {
  if (!keys.length) return { blocked: false, retryAfter: 0, blockedUntil: 0 };
  const rows = await db
    .select({ blockedUntil: rateLimits.blockedUntil })
    .from(rateLimits)
    .where(inArray(rateLimits.key, keys));
  const blockedUntil = rows.reduce(
    (latest, row) => Math.max(latest, row.blockedUntil ?? 0),
    0,
  );
  return {
    blocked: blockedUntil > now,
    retryAfter: blockedUntil > now ? Math.max(1, Math.ceil((blockedUntil - now) / 1000)) : 0,
    blockedUntil,
  };
}

/**
 * Atomically rotates the windows and increments the counters, then applies
 * the longest lock the counters earned. The upsert's RETURNING keeps
 * concurrent failures from losing increments.
 */
export async function recordRateLimitHit(db: GymlogDb, keys: string[], now = Date.now()) {
  for (const key of keys) {
    const cutoff15 = now - RATE_LIMIT_WINDOWS.short.ms;
    const cutoff60 = now - RATE_LIMIT_WINDOWS.medium.ms;
    const cutoff1440 = now - RATE_LIMIT_WINDOWS.long.ms;
    const rows = await db
      .insert(rateLimits)
      .values({
        key,
        attempts15: 1,
        window15Start: now,
        attempts60: 1,
        window60Start: now,
        attempts1440: 1,
        window1440Start: now,
        blockedUntil: 0,
        updatedAt: now,
      })
      .onConflictDoUpdate({
        target: rateLimits.key,
        set: {
          attempts15: sql`CASE WHEN ${rateLimits.window15Start} <= ${cutoff15} THEN 1 ELSE ${rateLimits.attempts15} + 1 END`,
          window15Start: sql`CASE WHEN ${rateLimits.window15Start} <= ${cutoff15} THEN ${now} ELSE ${rateLimits.window15Start} END`,
          attempts60: sql`CASE WHEN ${rateLimits.window60Start} <= ${cutoff60} THEN 1 ELSE ${rateLimits.attempts60} + 1 END`,
          window60Start: sql`CASE WHEN ${rateLimits.window60Start} <= ${cutoff60} THEN ${now} ELSE ${rateLimits.window60Start} END`,
          attempts1440: sql`CASE WHEN ${rateLimits.window1440Start} <= ${cutoff1440} THEN 1 ELSE ${rateLimits.attempts1440} + 1 END`,
          window1440Start: sql`CASE WHEN ${rateLimits.window1440Start} <= ${cutoff1440} THEN ${now} ELSE ${rateLimits.window1440Start} END`,
          updatedAt: now,
        },
      })
      .returning({
        attempts15: rateLimits.attempts15,
        attempts60: rateLimits.attempts60,
        attempts1440: rateLimits.attempts1440,
        blockedUntil: rateLimits.blockedUntil,
      });
    const row = rows[0];
    if (!row) continue;
    const duration = lockDuration(row);
    if (!duration) continue;
    const blockedUntil = Math.max(row.blockedUntil ?? 0, now + duration);
    await db
      .update(rateLimits)
      .set({ blockedUntil })
      .where(sql`${rateLimits.key} = ${key} AND ${rateLimits.blockedUntil} < ${blockedUntil}`);
  }
}

export async function resetRateLimit(db: GymlogDb, keys: string[]) {
  if (!keys.length) return;
  await db.delete(rateLimits).where(inArray(rateLimits.key, keys));
}

const hmacKeys = new Map<string, Promise<CryptoKey>>();

async function hmacKey(secret: string) {
  let pending = hmacKeys.get(secret);
  if (!pending) {
    pending = crypto.subtle.importKey(
      "raw",
      new TextEncoder().encode(secret),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    hmacKeys.set(secret, pending);
  }
  return pending;
}

/** Stable, non-reversible identifier for rate-limit keys and audit detail. */
export async function hashIdentifier(secret: string, value: string) {
  const normalized = value.trim().toLowerCase();
  const key = await hmacKey(secret);
  const signature = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(normalized));
  let hex = "";
  for (const byte of new Uint8Array(signature)) hex += byte.toString(16).padStart(2, "0");
  return hex;
}

export function ipRateLimitKey(scope: string, ip: string) {
  return `${scope}:ip:${ip}`;
}

export function emailRateLimitKey(scope: string, digest: string) {
  return `${scope}:email:${digest}`;
}

export function userRateLimitKey(scope: string, digest: string) {
  return `${scope}:user:${digest}`;
}

export function tokenRateLimitKey(scope: string, digest: string) {
  return `${scope}:token:${digest}`;
}
