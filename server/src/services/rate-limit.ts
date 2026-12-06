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
  blocked_until: number;
}

function lockDuration(row: Pick<RateLimitRow, "attempts15" | "attempts60" | "attempts1440">) {
  if (row.attempts1440 >= RATE_LIMIT_WINDOWS.long.max) return RATE_LIMIT_WINDOWS.long.lockMs;
  if (row.attempts60 >= RATE_LIMIT_WINDOWS.medium.max) return RATE_LIMIT_WINDOWS.medium.lockMs;
  if (row.attempts15 >= RATE_LIMIT_WINDOWS.short.max) return RATE_LIMIT_WINDOWS.short.lockMs;
  return 0;
}

export async function checkRateLimit(db: D1Database, keys: string[], now = Date.now()) {
  let blockedUntil = 0;
  for (const key of keys) {
    const row = await db
      .prepare("SELECT blocked_until FROM rate_limits WHERE key = ?")
      .bind(key)
      .first<{ blocked_until: number }>();
    if (row?.blocked_until && row.blocked_until > blockedUntil) blockedUntil = row.blocked_until;
  }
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
export async function recordRateLimitHit(db: D1Database, keys: string[], now = Date.now()) {
  for (const key of keys) {
    const cutoff15 = now - RATE_LIMIT_WINDOWS.short.ms;
    const cutoff60 = now - RATE_LIMIT_WINDOWS.medium.ms;
    const cutoff1440 = now - RATE_LIMIT_WINDOWS.long.ms;
    const row = await db
      .prepare(
        `INSERT INTO rate_limits (
           key, attempts15, window15_start, attempts60, window60_start,
           attempts1440, window1440_start, blocked_until, updated_at
         ) VALUES (?, 1, ?, 1, ?, 1, ?, 0, ?)
         ON CONFLICT(key) DO UPDATE SET
           attempts15 = CASE WHEN rate_limits.window15_start <= ? THEN 1 ELSE rate_limits.attempts15 + 1 END,
           window15_start = CASE WHEN rate_limits.window15_start <= ? THEN ? ELSE rate_limits.window15_start END,
           attempts60 = CASE WHEN rate_limits.window60_start <= ? THEN 1 ELSE rate_limits.attempts60 + 1 END,
           window60_start = CASE WHEN rate_limits.window60_start <= ? THEN ? ELSE rate_limits.window60_start END,
           attempts1440 = CASE WHEN rate_limits.window1440_start <= ? THEN 1 ELSE rate_limits.attempts1440 + 1 END,
           window1440_start = CASE WHEN rate_limits.window1440_start <= ? THEN ? ELSE rate_limits.window1440_start END,
           updated_at = excluded.updated_at
         RETURNING attempts15, attempts60, attempts1440, blocked_until`,
      )
      .bind(
        key,
        now,
        now,
        now,
        now,
        cutoff15,
        cutoff15,
        now,
        cutoff60,
        cutoff60,
        now,
        cutoff1440,
        cutoff1440,
        now,
      )
      .first<RateLimitRow>();
    if (!row) continue;
    const duration = lockDuration(row);
    if (!duration) continue;
    const blockedUntil = Math.max(row.blocked_until ?? 0, now + duration);
    await db
      .prepare("UPDATE rate_limits SET blocked_until = ? WHERE key = ? AND blocked_until < ?")
      .bind(blockedUntil, key, blockedUntil)
      .run();
  }
}

export async function resetRateLimit(db: D1Database, keys: string[]) {
  for (const key of keys) {
    await db.prepare("DELETE FROM rate_limits WHERE key = ?").bind(key).run();
  }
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
