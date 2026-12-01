import type { Context } from "hono";
import { Hono } from "hono";
import { eq } from "drizzle-orm";
import { verifyOAuthQueryParams } from "@better-auth/oauth-provider";
import type { AppBindings } from "../env";
import { getAuth } from "../auth-instance";
import { createDb } from "../db";
import { oauthClient } from "../db/auth-schema";
import { renderConsent, renderSignIn } from "../pages";

const CSRF_COOKIE = "gymlog_csrf";

function randomToken() {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  return [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function readCookie(header: string | null, name: string) {
  if (!header) return null;
  for (const part of header.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return null;
}

function cookie(name: string, value: string, secure: boolean, maxAge = 600) {
  return `${name}=${encodeURIComponent(value)}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAge}${secure ? "; Secure" : ""}`;
}

function isSecure(c: Context<AppBindings>) {
  return c.env.BETTER_AUTH_URL.startsWith("https://");
}

function appendSetCookies(c: Context<AppBindings>, response: Response) {
  for (const value of response.headers.getSetCookie()) {
    c.header("Set-Cookie", value, { append: true });
  }
}

function safeRedirect(c: Context<AppBindings>, target: string | undefined, fallback = "/") {
  if (!target) return fallback;
  try {
    const url = new URL(target, c.env.BETTER_AUTH_URL);
    const base = new URL(c.env.BETTER_AUTH_URL);
    if (url.origin !== base.origin) return fallback;
    return url.toString();
  } catch {
    return fallback;
  }
}

function parseFormValue(body: Record<string, unknown>, key: string) {
  const value = body[key];
  return Array.isArray(value) ? String(value[0] ?? "") : typeof value === "string" ? value : "";
}

export const pageRoutes = new Hono<AppBindings>();

// The consent screen is the only gate between a client and the user's diary,
// so it must not be embeddable by a third-party page (clickjacking).
const pageSecurityHeaders = async (c: Context<AppBindings>, next: () => Promise<void>) => {
  c.header(
    "Content-Security-Policy",
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
  );
  c.header("X-Frame-Options", "DENY");
  c.header("X-Content-Type-Options", "nosniff");
  c.header("Referrer-Policy", "no-referrer");
  c.header("Cache-Control", "no-store");
  await next();
};

pageRoutes.use("/sign-in", pageSecurityHeaders);
pageRoutes.use("/consent", pageSecurityHeaders);

pageRoutes.get("/sign-in", async (c) => {
  const csrf = randomToken();
  c.header("Set-Cookie", cookie(CSRF_COOKIE, csrf, isSecure(c)));
  const oauthQuery = new URL(c.req.url).searchParams.toString();
  return c.html(renderSignIn({ oauthQuery, csrf }));
});

pageRoutes.post("/sign-in", async (c) => {
  const body = await c.req.parseBody();
  const csrf = parseFormValue(body, "csrf");
  const cookieToken = readCookie(c.req.header("cookie") ?? null, CSRF_COOKIE);
  if (!csrf || !cookieToken || csrf !== cookieToken) {
    c.header("Set-Cookie", cookie(CSRF_COOKIE, randomToken(), isSecure(c)));
    return c.html(renderSignIn({ error: "Сессия формы истекла. Попробуйте снова.", csrf: randomToken() }), 400);
  }
  const email = parseFormValue(body, "email");
  const password = parseFormValue(body, "password");
  const oauthQuery = parseFormValue(body, "oauth_query");
  const auth = getAuth(c.env);
  const response = await auth.handler(
    new Request(new URL("/api/auth/sign-in/email", c.env.BETTER_AUTH_URL), {
      method: "POST",
      headers: {
        "content-type": "application/json",
        cookie: c.req.header("cookie") ?? "",
        ...(c.req.header("origin") ? { origin: c.req.header("origin")! } : {}),
      },
      body: JSON.stringify({ email, password }),
    }),
  );
  if (!response.ok) {
    const payload = (await response.json().catch(() => ({}))) as { message?: string };
    const nextToken = randomToken();
    c.header("Set-Cookie", cookie(CSRF_COOKIE, nextToken, isSecure(c)));
    return c.html(
      renderSignIn({
        oauthQuery,
        error: payload.message ?? "Неверный email или пароль.",
        csrf: nextToken,
      }),
      401,
    );
  }
  appendSetCookies(c, response);
  const target = oauthQuery
    ? `${c.env.BETTER_AUTH_URL.replace(/\/+$/, "")}/api/auth/oauth2/authorize?${oauthQuery}`
    : "/";
  return c.redirect(safeRedirect(c, target));
});

pageRoutes.get("/consent", async (c) => {
  const auth = getAuth(c.env);
  const session = await auth.api.getSession({ headers: c.req.raw.headers });
  const query = new URL(c.req.url).searchParams.toString();
  if (!(await verifyOAuthQueryParams(query, c.env.BETTER_AUTH_SECRET))) {
    return c.text("Ссылка согласия недействительна или истекла. Начните вход заново.", 400);
  }
  if (!session) {
    return c.redirect(`/sign-in?${query}`);
  }
  const clientId = c.req.query("client_id") ?? "";
  const scopes = (c.req.query("scope") ?? "").split(" ").filter(Boolean);
  if (!clientId) return c.text("client_id отсутствует", 400);
  const db = createDb(c.env.DB);
  const rows = await db.select().from(oauthClient).where(eq(oauthClient.clientId, clientId)).limit(1);
  const client = rows[0];
  const csrf = randomToken();
  c.header("Set-Cookie", cookie(CSRF_COOKIE, csrf, isSecure(c)));
  return c.html(
    renderConsent({
      clientName: client?.name ?? clientId,
      clientId,
      email: session.user.email,
      scopes,
      oauthQuery: query,
      csrf,
    }),
  );
});

pageRoutes.post("/consent", async (c) => {
  const body = await c.req.parseBody();
  const csrf = parseFormValue(body, "csrf");
  const cookieToken = readCookie(c.req.header("cookie") ?? null, CSRF_COOKIE);
  if (!csrf || !cookieToken || csrf !== cookieToken) {
    return c.text("CSRF-проверка не пройдена. Откройте страницу согласия заново.", 400);
  }
  const oauthQuery = parseFormValue(body, "oauth_query");
  const decision = parseFormValue(body, "decision");
  const accept = decision === "allow";
  const auth = getAuth(c.env);
  const response = await auth.handler(
    new Request(new URL("/api/auth/oauth2/consent", c.env.BETTER_AUTH_URL), {
      method: "POST",
      headers: {
        "content-type": "application/json",
        cookie: c.req.header("cookie") ?? "",
        ...(c.req.header("origin") ? { origin: c.req.header("origin")! } : {}),
      },
      body: JSON.stringify({ oauth_query: oauthQuery, accept }),
    }),
  );
  if (!response.ok) {
    const message = await response.text();
    return c.text(`Не удалось обработать согласие: ${message}`, response.status as 400);
  }
  appendSetCookies(c, response);
  const payload = (await response.json()) as { redirect?: boolean; url?: string };
  return c.redirect(payload.url ?? "/");
});
