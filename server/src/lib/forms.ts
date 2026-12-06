import type { Context } from "hono";
import { baseUrl, type AppBindings } from "../env";

export async function formReader(c: Context<AppBindings>) {
  const body = await c.req.parseBody();
  return (key: string) => {
    const value = body[key];
    return Array.isArray(value) ? String(value[0] ?? "") : typeof value === "string" ? value : "";
  };
}

/** Append every Set-Cookie from a Better Auth response to the Hono response. */
export function copySetCookies(c: Context<AppBindings>, response: Response) {
  for (const value of response.headers.getSetCookie()) {
    c.header("Set-Cookie", value, { append: true });
  }
}

/**
 * Only local paths may be used as a post-login target. Protocol-relative
 * URLs, absolute URLs, backslashes and control characters are rejected.
 */
export function safeNext(value: string | null | undefined, fallback = "/") {
  if (!value) return fallback;
  const trimmed = value.trim();
  if (!trimmed || trimmed.length > 500) return fallback;
  if (!trimmed.startsWith("/") || trimmed.startsWith("//")) return fallback;
  if (trimmed.includes("\\") || /[\u0000-\u001f\u007f]/.test(trimmed)) return fallback;
  try {
    const base = "https://gymlog.invalid";
    const url = new URL(trimmed, base);
    if (url.origin !== base) return fallback;
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return fallback;
  }
}

/**
 * Rejects an explicitly foreign Origin. Browsers may omit Origin on a
 * same-origin form POST, and privacy-hardened/webview clients send the opaque
 * `null` origin; both are allowed because the CSRF token remains the primary
 * check for every cookie-authenticated form/action. A real foreign origin is
 * never accepted.
 */
export function sameOrigin(c: Context<AppBindings>) {
  const fetchSite = c.req.header("sec-fetch-site");
  if (fetchSite && fetchSite !== "same-origin" && fetchSite !== "none") return false;
  const origin = c.req.header("origin");
  if (!origin || origin === "null") return true;
  try {
    const expected = new URL(c.env.BETTER_AUTH_URL).origin;
    const actual = new URL(origin).origin;
    return actual === expected;
  } catch {
    return false;
  }
}

export function clientIp(c: Context<AppBindings>) {
  const value =
    c.req.header("cf-connecting-ip") ??
    c.req.header("x-forwarded-for")?.split(",")[0]?.trim() ??
    "unknown";
  return value.slice(0, 100);
}

/**
 * Headers for a server-side Better Auth API call. Origin is pinned to the
 * Worker because privacy modes can send `Origin: null` on an otherwise valid
 * same-origin form; the form's CSRF token is validated before this helper is
 * used. Only credentials/network metadata are copied.
 */
export function trustedAuthHeaders(c: Context<AppBindings>) {
  const headers = new Headers({ origin: baseUrl(c.env) });
  for (const name of ["cookie", "user-agent", "cf-connecting-ip", "x-forwarded-for"]) {
    const value = c.req.header(name);
    if (value) headers.set(name, value);
  }
  return headers;
}
