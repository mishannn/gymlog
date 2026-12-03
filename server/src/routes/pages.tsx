import { verifyOAuthQueryParams } from "@better-auth/oauth-provider";
import { eq } from "drizzle-orm";
import type { Context } from "hono";
import { Hono } from "hono";
import { getCookie, setCookie } from "hono/cookie";
import { getAuth } from "../auth";
import { createDb } from "../db";
import { oauthClient } from "../db/auth-schema";
import { baseUrl, type AppBindings } from "../env";
import { detectLocale, t, type Locale } from "../i18n";
import { ConsentPage, HomePage, MessagePage, SignInPage } from "../views/pages";

const CSRF_COOKIE = "gymlog_csrf";
const CSRF_MAX_AGE = 60 * 10;

export const pageRoutes = new Hono<AppBindings>();

function pageLocale(c: Context<AppBindings>): Locale {
  return detectLocale(c.req.header("accept-language"));
}

// The consent screen is the only gate between a client and the user's diary,
// so no page may be embedded by a third-party site (clickjacking).
//
// `form-action` is deliberately absent: the OAuth answer leaves this origin by
// redirecting the form submission to the client's callback (the SPA, an MCP
// client), and the browser applies `form-action` to those redirects too. With
// `form-action 'self'` the browser silently drops the final redirect and the
// user stays on the form forever. Both forms post only to this Worker, and the
// pages contain no untrusted markup, so the directive protects nothing here.
pageRoutes.use("*", async (c, next) => {
  c.header(
    "Content-Security-Policy",
    "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
  );
  c.header("X-Frame-Options", "DENY");
  c.header("X-Content-Type-Options", "nosniff");
  c.header("Referrer-Policy", "no-referrer");
  c.header("Cache-Control", "no-store");
  await next();
});

function randomToken() {
  return crypto.randomUUID().replaceAll("-", "");
}

function issueCsrfToken(c: Context<AppBindings>) {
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

function csrfTokenIsValid(c: Context<AppBindings>, formToken: string) {
  const cookieToken = getCookie(c, CSRF_COOKIE);
  return Boolean(cookieToken && formToken && cookieToken === formToken);
}

function copySetCookies(c: Context<AppBindings>, response: Response) {
  for (const value of response.headers.getSetCookie()) {
    c.header("Set-Cookie", value, { append: true });
  }
}

async function formReader(c: Context<AppBindings>) {
  const body = await c.req.parseBody();
  return (key: string) => {
    const value = body[key];
    return Array.isArray(value) ? String(value[0] ?? "") : typeof value === "string" ? value : "";
  };
}

/**
 * Calls a Better Auth endpoint from our own form handler.
 *
 * `origin` is pinned to the Worker itself: Better Auth validates the origin of
 * cookie-bearing requests, while a browser is free to omit `Origin` (some
 * desktop webviews send nothing or `null`) on a same-origin form POST. The
 * form is already protected by the CSRF token; the origin header here only
 * describes who is calling Better Auth, and that is always this Worker.
 */
function callAuth(c: Context<AppBindings>, path: string, body: unknown) {
  const headers = new Headers({
    "content-type": "application/json",
    origin: baseUrl(c.env),
  });
  for (const name of ["cookie", "user-agent", "cf-connecting-ip", "x-forwarded-for"]) {
    const value = c.req.header(name);
    if (value) headers.set(name, value);
  }
  return getAuth(c.env).handler(
    new Request(`${baseUrl(c.env)}${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
    }),
  );
}

pageRoutes.get("/", (c) => c.html(<HomePage locale={pageLocale(c)} />));

pageRoutes.get("/sign-in", (c) => {
  const csrf = issueCsrfToken(c);
  const oauthQuery = new URL(c.req.url).searchParams.toString();
  return c.html(
    <SignInPage oauthQuery={oauthQuery} csrf={csrf} locale={pageLocale(c)} />,
  );
});

pageRoutes.post("/sign-in", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c);
  const oauthQuery = form("oauth_query");
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return c.html(
      <SignInPage
        oauthQuery={oauthQuery}
        error={t(locale, "signIn.formExpired")}
        csrf={issueCsrfToken(c)}
        locale={locale}
      />,
      400,
    );
  }

  const response = await callAuth(c, "/api/auth/sign-in/email", {
    email: form("email"),
    password: form("password"),
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => ({}))) as { message?: string };
    return c.html(
      <SignInPage
        oauthQuery={oauthQuery}
        error={payload.message ?? t(locale, "signIn.invalidCredentials")}
        csrf={issueCsrfToken(c)}
        locale={locale}
      />,
      401,
    );
  }

  copySetCookies(c, response);
  const target = oauthQuery
    ? `${baseUrl(c.env)}/api/auth/oauth2/authorize?${oauthQuery}`
    : "/";
  return c.redirect(target);
});

pageRoutes.get("/consent", async (c) => {
  const auth = getAuth(c.env);
  const locale = pageLocale(c);
  const session = await auth.api.getSession({ headers: c.req.raw.headers });
  const query = new URL(c.req.url).searchParams.toString();
  if (!(await verifyOAuthQueryParams(query, c.env.BETTER_AUTH_SECRET))) {
    return c.html(
      <MessagePage
        title={t(locale, "consent.invalidLinkTitle")}
        message={t(locale, "consent.invalidLinkMessage")}
        locale={locale}
      />,
      400,
    );
  }
  if (!session) return c.redirect(`/sign-in?${query}`);

  const clientId = c.req.query("client_id") ?? "";
  if (!clientId) {
    return c.html(
      <MessagePage
        title={t(locale, "consent.errorTitle")}
        message={t(locale, "consent.missingClientId")}
        locale={locale}
      />,
      400,
    );
  }
  const db = createDb(c.env.DB);
  const rows = await db.select().from(oauthClient).where(eq(oauthClient.clientId, clientId)).limit(1);
  const scopes = (c.req.query("scope") ?? "").split(" ").filter(Boolean);

  return c.html(
    <ConsentPage
      clientName={rows[0]?.name ?? clientId}
      clientId={clientId}
      email={session.user.email}
      scopes={scopes}
      oauthQuery={query}
      csrf={issueCsrfToken(c)}
      locale={locale}
    />,
  );
});

pageRoutes.post("/consent", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c);
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return c.html(
      <MessagePage
        title={t(locale, "consent.expiredTitle")}
        message={t(locale, "consent.csrfFailed")}
        locale={locale}
      />,
      400,
    );
  }

  const response = await callAuth(c, "/api/auth/oauth2/consent", {
    oauth_query: form("oauth_query"),
    accept: form("decision") === "allow",
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => ({}))) as { message?: string };
    return c.html(
      <MessagePage
        title={t(locale, "consent.failedTitle")}
        message={payload.message ?? t(locale, "consent.failedMessage")}
        locale={locale}
      />,
      400,
    );
  }

  copySetCookies(c, response);
  const payload = (await response.json()) as { url?: string };
  return c.redirect(payload.url ?? "/");
});
