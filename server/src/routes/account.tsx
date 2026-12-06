import { verifyPassword } from "better-auth/crypto";
import { eq } from "drizzle-orm";
import type { Context } from "hono";
import { Hono } from "hono";
import { getAuth } from "../auth";
import { createDb, type GymlogDb } from "../db";
import { account as authAccount, user } from "../db/auth-schema";
import { userApproval } from "../db/schema";
import { appHomeUrl, baseUrl, type AppBindings } from "../env";
import { isAdminRole, userState, type UserState } from "../lib/approval";
import {
  constantTimeEqual,
  csrfTokenIsValid,
  issueCsrfToken,
} from "../lib/csrf";
import {
  clientIp,
  copySetCookies,
  formReader,
  sameOrigin,
  trustedAuthHeaders,
} from "../lib/forms";
import { currentPath, pageLocale } from "../lib/locale";
import { noIndexHeaders } from "../lib/security";
import { t, type Locale } from "../i18n";
import {
  countActiveAdmins,
  revokeUserOAuthGrants,
} from "../services/accounts";
import { recordAdminAudit } from "../services/admin-audit";
import {
  checkRateLimit,
  hashIdentifier,
  ipRateLimitKey,
  recordRateLimitHit,
  resetRateLimit,
  userRateLimitKey,
} from "../services/rate-limit";
import { deleteUserData } from "../services/user-data";
import { AccountPage } from "../views/account";
import { MessagePage } from "../views/pages";

export const accountRoutes = new Hono<AppBindings>();

accountRoutes.use("*", noIndexHeaders);

accountRoutes.use("*", async (c, next) => {
  const locale = pageLocale(c);
  const session = await getAuth(c.env).api.getSession({ headers: c.req.raw.headers });
  if (!session) {
    return c.redirect(`/sign-in?next=%2Faccount&lang=${locale}`);
  }
  c.set("accountUser", {
    id: session.user.id,
    email: session.user.email,
    name: session.user.name,
    role: (session.user as { role?: string | null }).role ?? null,
  });
  await next();
});

function accountUser(c: Context<AppBindings>) {
  const value = c.get("accountUser");
  if (!value) throw new Error("account middleware did not run");
  return value;
}

type AccountProfile = {
  id: string;
  email: string;
  name: string;
  role: string | null;
  banned: boolean | null;
  banReason: string | null;
  createdAt: Date | number | null;
  approvalStatus: string | null;
};

async function loadAccount(db: GymlogDb, userId: string) {
  const rows = await db
    .select({
      id: user.id,
      email: user.email,
      name: user.name,
      role: user.role,
      banned: user.banned,
      banReason: user.banReason,
      createdAt: user.createdAt,
      approvalStatus: userApproval.status,
    })
    .from(user)
    .leftJoin(userApproval, eq(userApproval.userId, user.id))
    .where(eq(user.id, userId))
    .limit(1);
  return rows[0] ?? null;
}

async function accountSnapshot(env: AppBindings["Bindings"], userId: string) {
  const db = createDb(env.DB);
  const [profile, activeAdmins] = await Promise.all([
    loadAccount(db, userId),
    countActiveAdmins(db),
  ]);
  if (!profile) return null;
  return { profile, activeAdmins, db };
}

function accountState(profile: AccountProfile): UserState {
  return userState({
    role: profile.role,
    banned: profile.banned,
    banReason: profile.banReason,
    approvalStatus: profile.approvalStatus,
  });
}

function renderAccount(
  c: Context<AppBindings>,
  snapshot: { profile: AccountProfile; activeAdmins: number },
  options: {
    locale: Locale;
    error?: string;
    notice?: string | null;
    status?: 200 | 400 | 429 | 500;
  },
) {
  const lastAdmin =
    isAdminRole(snapshot.profile.role) &&
    !snapshot.profile.banned &&
    snapshot.activeAdmins <= 1;
  return c.html(
    <AccountPage
      profile={{
        email: snapshot.profile.email,
        name: snapshot.profile.name,
        role: snapshot.profile.role,
        createdAt: snapshot.profile.createdAt,
        state: accountState(snapshot.profile),
      }}
      activeAdmins={snapshot.activeAdmins}
      lastAdmin={lastAdmin}
      csrf={issueCsrfToken(c)}
      locale={options.locale}
      currentPath={currentPath(c)}
      homeUrl={appHomeUrl(c.env) ?? undefined}
      error={options.error}
      notice={options.notice ?? null}
    />,
    options.status ?? 200,
  );
}

async function renderAccountError(
  c: Context<AppBindings>,
  locale: Locale,
  error: string,
  status: 400 | 429 | 500,
) {
  const snapshot = await accountSnapshot(c.env, accountUser(c).id);
  if (!snapshot) return c.redirect(`/sign-in?next=%2Faccount&lang=${locale}`);
  return renderAccount(c, snapshot, { locale, error, status });
}

async function actionRateKeys(c: Context<AppBindings>, scope: string) {
  return [
    ipRateLimitKey(scope, clientIp(c)),
    userRateLimitKey(
      scope,
      await hashIdentifier(c.env.BETTER_AUTH_SECRET, accountUser(c).id),
    ),
  ];
}

function csrfFailure(c: Context<AppBindings>, locale: Locale) {
  return c.html(
    <MessagePage
      title={t(locale, "security.forbiddenTitle")}
      message={t(locale, "consent.csrfFailed")}
      locale={locale}
      currentPath={currentPath(c)}
      noindex
    />,
    400,
  );
}

function originFailure(c: Context<AppBindings>, locale: Locale) {
  return c.html(
    <MessagePage
      title={t(locale, "security.forbiddenTitle")}
      message={t(locale, "security.forbiddenMessage")}
      locale={locale}
      currentPath={currentPath(c)}
      noindex
    />,
    403,
  );
}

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

accountRoutes.get("/", async (c) => {
  const locale = pageLocale(c);
  const snapshot = await accountSnapshot(c.env, accountUser(c).id);
  if (!snapshot) return c.redirect(`/sign-in?next=%2Faccount&lang=${locale}`);
  return renderAccount(c, snapshot, {
    locale,
    notice: c.req.query("notice") ?? null,
  });
});

accountRoutes.post("/password", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!sameOrigin(c)) return originFailure(c, locale);
  if (!csrfTokenIsValid(c, form("csrf"))) return csrfFailure(c, locale);

  const currentPassword = form("current_password") || form("password");
  const newPassword = form("new_password");
  const confirmation = form("new_password_confirm") || form("confirm_password");
  if (!currentPassword || !newPassword) {
    return renderAccountError(c, locale, t(locale, "account.passwordError"), 400);
  }
  if (newPassword.length < 8) {
    return renderAccountError(c, locale, t(locale, "register.passwordTooShort"), 400);
  }
  if (newPassword.length > 200) {
    return renderAccountError(c, locale, t(locale, "register.passwordTooLong"), 400);
  }
  if (newPassword !== confirmation) {
    return renderAccountError(c, locale, t(locale, "register.passwordMismatch"), 400);
  }

  const keys = await actionRateKeys(c, "password");
  const limited = await checkRateLimit(c.env.DB, keys);
  if (limited.blocked) {
    c.header("Retry-After", String(limited.retryAfter));
    return renderAccountError(
      c,
      locale,
      t(locale, "security.rateLimited", { seconds: limited.retryAfter }),
      429,
    );
  }

  const response = await callAuth(c, "/api/auth/change-password", {
    currentPassword,
    newPassword,
    revokeOtherSessions: true,
  });
  if (!response.ok) {
    await recordRateLimitHit(c.env.DB, keys);
    const blocked = await checkRateLimit(c.env.DB, keys);
    if (blocked.blocked) {
      c.header("Retry-After", String(blocked.retryAfter));
      return renderAccountError(
        c,
        locale,
        t(locale, "security.rateLimited", { seconds: blocked.retryAfter }),
        429,
      );
    }
    return renderAccountError(c, locale, t(locale, "account.passwordError"), 400);
  }

  copySetCookies(c, response);
  const userId = accountUser(c).id;
  const db = createDb(c.env.DB);
  await revokeUserOAuthGrants(db, userId);
  await recordAdminAudit(db, {
    actorUserId: userId,
    action: "account.password_change",
    targetType: "user",
    targetId: userId,
    ipAddress: c.req.header("cf-connecting-ip") ?? null,
  });
  await resetRateLimit(c.env.DB, keys);
  return c.redirect(`/account?lang=${locale}&notice=passwordChanged`);
});

accountRoutes.post("/delete", async (c) => {
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!sameOrigin(c)) return originFailure(c, locale);
  if (!csrfTokenIsValid(c, form("csrf"))) return csrfFailure(c, locale);

  const userId = accountUser(c).id;
  const snapshot = await accountSnapshot(c.env, userId);
  if (!snapshot) return c.redirect(`/sign-in?next=%2Faccount&lang=${locale}`);

  const keys = await actionRateKeys(c, "account-delete");
  const limited = await checkRateLimit(c.env.DB, keys);
  if (limited.blocked) {
    c.header("Retry-After", String(limited.retryAfter));
    return renderAccountError(
      c,
      locale,
      t(locale, "security.rateLimited", { seconds: limited.retryAfter }),
      429,
    );
  }

  const password = form("current_password") || form("password");
  const email = (form("confirm_email") || form("email")).trim().toLowerCase();
  const accountRows = await snapshot.db
    .select({ password: authAccount.password })
    .from(authAccount)
    .where(eq(authAccount.userId, userId));
  const hash = accountRows.find((row) => Boolean(row.password))?.password ?? null;
  const passwordValid =
    Boolean(hash && password) &&
    (await verifyPassword({ hash: hash!, password }).catch(() => false));
  const emailValid =
    Boolean(email) &&
    constantTimeEqual(snapshot.profile.email.trim().toLowerCase(), email);

  if (!passwordValid || !emailValid) {
    await recordRateLimitHit(c.env.DB, keys);
    const blocked = await checkRateLimit(c.env.DB, keys);
    if (blocked.blocked) {
      c.header("Retry-After", String(blocked.retryAfter));
      return renderAccountError(
        c,
        locale,
        t(locale, "security.rateLimited", { seconds: blocked.retryAfter }),
        429,
      );
    }
    return renderAccountError(c, locale, t(locale, "account.delete.error"), 400);
  }

  const lastAdmin =
    isAdminRole(snapshot.profile.role) &&
    !snapshot.profile.banned &&
    snapshot.activeAdmins <= 1;
  if (lastAdmin && !form("confirm_last_admin")) {
    return renderAccountError(c, locale, t(locale, "account.delete.lastAdminRequired"), 400);
  }

  const signOutResponse = await callAuth(c, "/api/auth/sign-out", {});
  if (!signOutResponse.ok) {
    console.error("account deletion sign-out failed", signOutResponse.status);
    return renderAccountError(c, locale, t(locale, "account.delete.error"), 500);
  }
  copySetCookies(c, signOutResponse);

  try {
    await deleteUserData(c.env, userId, {
      actorUserId: userId,
      action: "account.delete",
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch (error) {
    console.error(
      "account deletion failed",
      error instanceof Error ? error.message : "unknown error",
    );
    return c.html(
      <MessagePage
        title={t(locale, "account.delete.error")}
        message={t(locale, "account.delete.error")}
        locale={locale}
        currentPath={currentPath(c)}
        noindex
      />,
      500,
    );
  }

  await resetRateLimit(c.env.DB, keys);
  return c.redirect(`/sign-in?deleted=1&lang=${locale}`);
});
