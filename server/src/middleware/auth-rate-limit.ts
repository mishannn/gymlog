import type { MiddlewareHandler } from "hono";
import type { AppBindings } from "../env";
import { clientIp } from "../lib/forms";
import {
  checkRateLimit,
  emailRateLimitKey,
  hashIdentifier,
  ipRateLimitKey,
  recordRateLimitHit,
  resetRateLimit,
  tokenRateLimitKey,
} from "../services/rate-limit";

type Scope = "login" | "register" | "token" | "bootstrap";

async function readField(c: Parameters<MiddlewareHandler<AppBindings>>[0], names: string[]) {
  try {
    const clone = c.req.raw.clone();
    const contentType = clone.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      const payload = (await clone.json()) as Record<string, unknown>;
      for (const name of names) {
        const value = payload[name];
        if (typeof value === "string" && value) return value;
      }
      return "";
    }
    if (
      contentType.includes("application/x-www-form-urlencoded") ||
      contentType.includes("multipart/form-data")
    ) {
      const form = await clone.formData();
      for (const name of names) {
        const value = form.get(name);
        if (typeof value === "string" && value) return value;
      }
      return "";
    }
    const text = await clone.text();
    const form = new URLSearchParams(text);
    for (const name of names) {
      const value = form.get(name);
      if (value) return value;
    }
  } catch {
    /* an unreadable body is simply rate-limited by IP */
  }
  return "";
}

/**
 * Durable guard for Better Auth's own endpoints. It sees the same
 * `cf-connecting-ip` header as Better Auth, hashes the identifier with the
 * auth secret and clears the keys after a successful request.
 */
export function authRateLimit(
  scope: Scope,
  options: { email?: boolean; tokenFields?: string[] } = {},
): MiddlewareHandler<AppBindings> {
  return async (c, next) => {
    const ip = clientIp(c);
    const keys = [ipRateLimitKey(scope, ip)];
    if (options.email) {
      const email = (await readField(c, ["email"])).trim().toLowerCase();
      if (email) {
        keys.push(
          emailRateLimitKey(
            scope,
            await hashIdentifier(c.env.BETTER_AUTH_SECRET, email),
          ),
        );
      }
    }
    if (options.tokenFields?.length) {
      const token = await readField(c, options.tokenFields);
      if (token) {
        keys.push(
          tokenRateLimitKey(
            scope,
            await hashIdentifier(c.env.BETTER_AUTH_SECRET, token),
          ),
        );
      }
    }

    const limited = await checkRateLimit(c.env.DB, keys);
    if (limited.blocked) {
      c.header("Retry-After", String(limited.retryAfter));
      return c.json(
        {
          error: "RATE_LIMITED",
          message: "Too many attempts. Please try again later.",
        },
        429,
      );
    }

    await next();
    const status = c.res.status;
    if (status === 429 && !c.res.headers.has("retry-after")) {
      const retry = c.res.headers.get("x-retry-after");
      if (retry) c.header("Retry-After", retry);
    }
    if (status >= 200 && status < 300) {
      await resetRateLimit(c.env.DB, keys);
    } else if (status >= 400 && status < 500) {
      await recordRateLimitHit(c.env.DB, keys);
    }
  };
}
