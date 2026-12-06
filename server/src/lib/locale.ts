import type { Context } from "hono";
import { getCookie, setCookie } from "hono/cookie";
import { baseUrl, type AppBindings } from "../env";
import { LOCALE_COOKIE, resolveLocale, type Locale } from "../i18n";

const LOCALE_MAX_AGE = 60 * 60 * 24 * 365;

export function pageLocale(c: Context<AppBindings>, explicit?: string | null): Locale {
  const requested = explicit ?? c.req.query("lang");
  const locale = resolveLocale({
    explicit: requested,
    cookie: getCookie(c, LOCALE_COOKIE),
    acceptLanguage: c.req.header("accept-language"),
  });
  setCookie(c, LOCALE_COOKIE, locale, {
    path: "/",
    httpOnly: true,
    sameSite: "Lax",
    maxAge: LOCALE_MAX_AGE,
    secure: baseUrl(c.env).startsWith("https://"),
  });
  return locale;
}

export function currentPath(c: Context<AppBindings>) {
  const url = new URL(c.req.url);
  return `${url.pathname}${url.search}`;
}
