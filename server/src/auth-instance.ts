import { createAuth, type GymlogAuth } from "./auth";
import type { Env } from "./env";

const cache = new WeakMap<D1Database, Map<string, GymlogAuth>>();

export function getAuth(env: Env) {
  const key = [
    env.BETTER_AUTH_URL,
    env.MCP_RESOURCE,
    env.API_RESOURCE,
    env.APP_ORIGIN,
    env.BETTER_AUTH_SECRET,
  ].join("|");
  let byKey = cache.get(env.DB);
  if (!byKey) {
    byKey = new Map();
    cache.set(env.DB, byKey);
  }
  const existing = byKey.get(key);
  if (existing) return existing;
  const auth = createAuth(env);
  byKey.set(key, auth);
  return auth;
}
