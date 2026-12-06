import { verifyOAuthQueryParams } from "@better-auth/oauth-provider";
import { hashPassword } from "better-auth/crypto";
import { eq } from "drizzle-orm";
import type { Context } from "hono";
import { Hono } from "hono";
import { z } from "zod";
import { getAuth } from "../auth";
import { createDb } from "../db";
import { oauthClient } from "../db/auth-schema";
import { userApproval } from "../db/schema";
import { appHomeUrl, baseUrl, type AppBindings } from "../env";
import { csrfTokenIsValid, issueCsrfToken } from "../lib/csrf";
import {
  clientIp,
  formReader,
  safeNext,
  sameOrigin,
  trustedAuthHeaders,
} from "../lib/forms";
import { currentPath, pageLocale } from "../lib/locale";
import { t } from "../i18n";
import { recordAdminAudit } from "../services/admin-audit";
import {
  checkRateLimit,
  emailRateLimitKey,
  hashIdentifier,
  ipRateLimitKey,
  recordRateLimitHit,
  resetRateLimit,
} from "../services/rate-limit";
import {
  ConsentPage,
  HomePage,
  MessagePage,
  RegisterPage,
  RegisterSuccessPage,
  SignInPage,
} from "../views/pages";

export const pageRoutes = new Hono<AppBindings>();

function copySetCookies(c: Context<AppBindings>, response: Response) {
  for (const value of response.headers.getSetCookie()) {
    c.header("Set-Cookie", value, { append: true });
  }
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
  const headers = trustedAuthHeaders(c);
  headers.set("content-type", "application/json");
  return getAuth(c.env).handler(
    new Request(`${baseUrl(c.env)}${path}`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
    }),
  );
}

function oauthQueryFrom(c: Context<AppBindings>) {
  const explicit = c.req.query("oauth_query");
  if (explicit) return explicit.slice(0, 10_000);
  const params = new URL(c.req.url).searchParams;
  if (!params.get("client_id")) return "";
  return params.toString().slice(0, 10_000);
}

function rateLimitedPage(c: Context<AppBindings>, locale: ReturnType<typeof pageLocale>, retryAfter: number, mode: "signIn" | "register") {
  c.header("Retry-After", String(retryAfter));
  const message = t(locale, "security.rateLimited", { seconds: retryAfter });
  if (mode === "register") {
    return c.html(
      <RegisterPage
        csrf={issueCsrfToken(c)}
        locale={locale}
        currentPath={currentPath(c)}
        error={message}
        homeUrl={appHomeUrl(c.env) ?? undefined}
      />,
      429,
    );
  }
  return c.html(
    <SignInPage
      csrf={issueCsrfToken(c)}
      locale={locale}
      currentPath={currentPath(c)}
      error={message}
      homeUrl={appHomeUrl(c.env) ?? undefined}
    />,
    429,
  );
}

async function loginKeys(c: Context<AppBindings>, email: string) {
  const keys = [ipRateLimitKey("login", clientIp(c))];
  if (email) {
    keys.push(
      emailRateLimitKey(
        "login",
        await hashIdentifier(c.env.BETTER_AUTH_SECRET, email),
      ),
    );
  }
  return keys;
}

pageRoutes.get("/", (c) => {
  const configuredHome = c.env.APP_HOME_URL?.trim();
  if (configuredHome) return c.redirect(configuredHome);
  return c.html(
    <HomePage
      locale={pageLocale(c)}
      currentPath={currentPath(c)}
      homeUrl={appHomeUrl(c.env) ?? undefined}
    />,
  );
});

pageRoutes.get("/sign-in", async (c) => {
  const locale = pageLocale(c);
  const oauthQuery = oauthQueryFrom(c);
  const next = safeNext(c.req.query("next"), "");
  const homeUrl = appHomeUrl(c.env) ?? undefined;

  // A cookie session is enough for the Worker/admin pages, but the SPA uses
  // its own OAuth bearer tokens. Still, a bare sign-in page after signing in
  // is a dead end, so send those users to the app. OAuth and `next` requests
  // keep the form because they need to finish a specific flow.
  if (homeUrl && !oauthQuery && !next) {
    const session = await getAuth(c.env).api.getSession({ headers: c.req.raw.headers });
    if (session) return c.redirect(homeUrl);
  }

  return c.html(
    <SignInPage
      oauthQuery={oauthQuery}
      next={next}
      csrf={issueCsrfToken(c)}
      locale={locale}
      currentPath={currentPath(c)}
      homeUrl={homeUrl}
    />,
  );
});

pageRoutes.post("/sign-in", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!sameOrigin(c)) {
    return c.html(
      <MessagePage
        title={t(locale, "security.forbiddenTitle")}
        message={t(locale, "security.forbiddenMessage")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      403,
    );
  }
  const oauthQuery = form("oauth_query").slice(0, 10_000);
  const next = safeNext(form("next"), "");
  const homeUrl = appHomeUrl(c.env) ?? undefined;
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return c.html(
      <SignInPage
        oauthQuery={oauthQuery}
        next={next}
        error={t(locale, "signIn.formExpired")}
        csrf={issueCsrfToken(c)}
        locale={locale}
        currentPath={currentPath(c)}
        homeUrl={homeUrl}
      />,
      400,
    );
  }

  const email = form("email").trim().toLowerCase();
  const keys = await loginKeys(c, email);
  const limited = await checkRateLimit(c.env.DB, keys);
  if (limited.blocked) return rateLimitedPage(c, locale, limited.retryAfter, "signIn");

  const response = await callAuth(c, "/api/auth/sign-in/email", {
    email,
    password: form("password"),
  });
  if (!response.ok) {
    await recordRateLimitHit(c.env.DB, keys);
    const blocked = await checkRateLimit(c.env.DB, keys);
    if (blocked.blocked) return rateLimitedPage(c, locale, blocked.retryAfter, "signIn");
    if (response.status === 429) {
      const retry = Number(response.headers.get("x-retry-after") ?? "60");
      return rateLimitedPage(c, locale, Number.isFinite(retry) ? retry : 60, "signIn");
    }
    return c.html(
      <SignInPage
        oauthQuery={oauthQuery}
        next={next}
        error={t(locale, "signIn.invalidCredentials")}
        csrf={issueCsrfToken(c)}
        locale={locale}
        currentPath={currentPath(c)}
        homeUrl={homeUrl}
      />,
      401,
    );
  }

  await resetRateLimit(c.env.DB, keys);
  copySetCookies(c, response);
  if (oauthQuery) {
    return c.redirect(`${baseUrl(c.env)}/api/auth/oauth2/authorize?${oauthQuery}`);
  }
  if (next) return c.redirect(next);
  return c.redirect(appHomeUrl(c.env) ?? "/");
});

pageRoutes.get("/register", (c) => {
  const locale = pageLocale(c);
  return c.html(
    <RegisterPage
      oauthQuery={(c.req.query("oauth_query") ?? "").slice(0, 10_000)}
      next={safeNext(c.req.query("next"), "")}
      csrf={issueCsrfToken(c)}
      locale={locale}
      currentPath={currentPath(c)}
      homeUrl={appHomeUrl(c.env) ?? undefined}
    />,
  );
});

pageRoutes.post("/register", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!sameOrigin(c)) {
    return c.html(
      <MessagePage
        title={t(locale, "security.forbiddenTitle")}
        message={t(locale, "security.forbiddenMessage")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      403,
    );
  }
  const oauthQuery = form("oauth_query").slice(0, 10_000);
  const next = safeNext(form("next"), "");
  const homeUrl = appHomeUrl(c.env) ?? undefined;
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return c.html(
      <RegisterPage
        oauthQuery={oauthQuery}
        next={next}
        error={t(locale, "register.formExpired")}
        csrf={issueCsrfToken(c)}
        locale={locale}
        currentPath={currentPath(c)}
        homeUrl={homeUrl}
      />,
      400,
    );
  }

  const keys = [ipRateLimitKey("register", clientIp(c))];
  const limited = await checkRateLimit(c.env.DB, keys);
  if (limited.blocked) return rateLimitedPage(c, locale, limited.retryAfter, "register");
  await recordRateLimitHit(c.env.DB, keys);

  const name = form("name").trim();
  const email = form("email").trim().toLowerCase();
  const password = form("password");
  const confirmation = form("password_confirm");
  const error = (() => {
    if (form("website")) return null;
    if (!name || name.length > 100) return t(locale, "register.nameRequired");
    if (!z.string().email().safeParse(email).success) return t(locale, "register.invalidEmail");
    if (password.length < 8) return t(locale, "register.passwordTooShort");
    if (password.length > 200) return t(locale, "register.passwordTooLong");
    if (password !== confirmation) return t(locale, "register.passwordMismatch");
    return null;
  })();
  if (error) {
    return c.html(
      <RegisterPage
        oauthQuery={oauthQuery}
        next={next}
        email={email}
        name={name}
        error={error}
        csrf={issueCsrfToken(c)}
        locale={locale}
        currentPath={currentPath(c)}
        homeUrl={homeUrl}
      />,
      400,
    );
  }

  // Honeypot filled: behave exactly like a successful submission, but do not
  // create or reveal anything.
  if (form("website")) {
    return c.html(
      <RegisterSuccessPage
        oauthQuery={oauthQuery}
        next={next}
        locale={locale}
        currentPath={currentPath(c)}
      />,
    );
  }

  let userId: string | null = null;
  try {
    const created = await getAuth(c.env).api.createUser({
      body: { email, password, name, role: "user" },
    });
    userId = created.user.id;
  } catch (error) {
    const candidate = error as { body?: { code?: string }; message?: string };
    const duplicate =
      candidate.body?.code === "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL" ||
      /already exists/i.test(candidate.message ?? "");
    if (!duplicate) {
      console.error("registration failed", candidate.message ?? "unknown error");
      return c.html(
        <RegisterPage
          oauthQuery={oauthQuery}
          next={next}
          email={email}
          name={name}
          error={t(locale, "register.unavailable")}
          csrf={issueCsrfToken(c)}
          locale={locale}
          currentPath={currentPath(c)}
          homeUrl={homeUrl}
        />,
        500,
      );
    }
    // Equalize the duplicate path with the real one: Better Auth checks for an
    // existing email before hashing, which would otherwise leak account
    // existence through response timing.
    await hashPassword(password).catch(() => undefined);
  }

  if (userId) {
    const db = createDb(c.env.DB);
    try {
      await db
        .insert(userApproval)
        .values({
          userId,
          status: "pending",
          requestedAt: Date.now(),
        })
        .onConflictDoNothing();
    } catch (error) {
      // The default-ban hook still keeps the account locked; the admin queue
      // also recognises the pending ban reason when this insert is missing.
      console.error("approval row failed", error instanceof Error ? error.message : "unknown");
    }
    try {
      await recordAdminAudit(db, {
        action: "registration.pending",
        targetType: "user",
        targetId: userId,
        detail: { email },
        ipAddress: c.req.header("cf-connecting-ip") ?? null,
      });
    } catch (error) {
      // The account is already pending and locked by the ban flag; an audit
      // failure must not make the registration look unsuccessful.
      console.error("registration audit failed", error instanceof Error ? error.message : "unknown");
    }
  }

  return c.html(
    <RegisterSuccessPage
      oauthQuery={oauthQuery}
      next={next}
      locale={locale}
      currentPath={currentPath(c)}
    />,
  );
});

pageRoutes.post("/sign-out", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!sameOrigin(c)) {
    return c.html(
      <MessagePage
        title={t(locale, "security.forbiddenTitle")}
        message={t(locale, "security.forbiddenMessage")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      403,
    );
  }
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return c.html(
      <MessagePage
        title={t(locale, "security.forbiddenTitle")}
        message={t(locale, "consent.csrfFailed")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      400,
    );
  }
  const response = await callAuth(c, "/api/auth/sign-out", {});
  copySetCookies(c, response);
  return c.redirect(`/sign-in?lang=${locale}`);
});

pageRoutes.get("/consent", async (c) => {
  const auth = getAuth(c.env);
  const url = new URL(c.req.url);
  const requestedOverride = url.searchParams.get("lang_override");
  const override =
    requestedOverride === "en" || requestedOverride === "ru" ? requestedOverride : undefined;
  const locale = pageLocale(c, override);

  // `lang_override` is an unsigned display preference added by our own switch
  // link. Remove it before verifying/carrying the signed OAuth query; the
  // signature itself is never modified or re-signed.
  url.searchParams.delete("lang_override");
  const query = url.searchParams.toString();
  const session = await auth.api.getSession({ headers: c.req.raw.headers });

  if (!(await verifyOAuthQueryParams(query, c.env.BETTER_AUTH_SECRET))) {
    return c.html(
      <MessagePage
        title={t(locale, "consent.invalidLinkTitle")}
        message={t(locale, "consent.invalidLinkMessage")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      400,
    );
  }
  if (!session) return c.redirect(`/sign-in?${query}`);

  const clientId = url.searchParams.get("client_id") ?? "";
  if (!clientId) {
    return c.html(
      <MessagePage
        title={t(locale, "consent.errorTitle")}
        message={t(locale, "consent.missingClientId")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      400,
    );
  }
  const db = createDb(c.env.DB);
  const rows = await db.select().from(oauthClient).where(eq(oauthClient.clientId, clientId)).limit(1);
  const scopes = (url.searchParams.get("scope") ?? "").split(" ").filter(Boolean);
  const localeHref = (target: "en" | "ru") => {
    const switched = new URL(c.req.url);
    switched.searchParams.delete("lang_override");
    switched.searchParams.set("lang_override", target);
    return `${switched.pathname}${switched.search}`;
  };

  return c.html(
    <ConsentPage
      clientName={rows[0]?.name ?? clientId}
      clientId={clientId}
      email={session.user.email}
      scopes={scopes}
      oauthQuery={query}
      csrf={issueCsrfToken(c)}
      locale={locale}
      currentPath={currentPath(c)}
      localeHrefs={{ en: localeHref("en"), ru: localeHref("ru") }}
    />,
  );
});

pageRoutes.post("/consent", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!sameOrigin(c)) {
    return c.html(
      <MessagePage
        title={t(locale, "security.forbiddenTitle")}
        message={t(locale, "security.forbiddenMessage")}
        locale={locale}
        currentPath={currentPath(c)}
      />,
      403,
    );
  }
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return c.html(
      <MessagePage
        title={t(locale, "consent.expiredTitle")}
        message={t(locale, "consent.csrfFailed")}
        locale={locale}
        currentPath={currentPath(c)}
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
        currentPath={currentPath(c)}
      />,
      400,
    );
  }

  copySetCookies(c, response);
  const payload = (await response.json()) as { url?: string };
  return c.redirect(payload.url ?? "/");
});
