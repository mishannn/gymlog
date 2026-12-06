import type { Context } from "hono";
import { getCookie, setCookie } from "hono/cookie";
import { baseUrl, type AppBindings } from "../env";

export const CSRF_COOKIE = "gymlog_csrf";
export const CSRF_MAX_AGE = 60 * 10;

export function randomToken(byteLength = 32) {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Constant-time comparison for the double-submit CSRF token. */
export function constantTimeEqual(left: string, right: string) {
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  let diff = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    diff |= (a[index] ?? 0) ^ (b[index] ?? 0);
  }
  return diff === 0;
}

export function issueCsrfToken(c: Context<AppBindings>) {
  const token = randomToken();
  setCookie(c, CSRF_COOKIE, token, {
    path: "/",
    httpOnly: true,
    sameSite: "Lax",
    maxAge: CSRF_MAX_AGE,
    secure: baseUrl(c.env).startsWith("https://"),
  });
  return token;
}

export function csrfTokenIsValid(c: Context<AppBindings>, formToken: string) {
  const cookieToken = getCookie(c, CSRF_COOKIE);
  return Boolean(cookieToken && formToken && constantTimeEqual(cookieToken, formToken));
}
