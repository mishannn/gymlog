import { and, count, eq, like } from "drizzle-orm";
import type { Context, Next } from "hono";
import { Hono } from "hono";
import { z } from "zod";
import { getAuth, MCP_SCOPES, OAUTH_SCOPES } from "../auth";
import type { DatasetExercise } from "../catalog/reference";
import { seedDataset } from "../catalog/seed";
import { createDb } from "../db";
import {
  oauthClient,
  oauthClientResource,
  oauthResource,
  user,
} from "../db/auth-schema";
import { userApproval } from "../db/schema";
import { apiResource, mcpResource, type AppBindings } from "../env";
import { isAdminRole, userState } from "../lib/approval";
import { csrfTokenIsValid, issueCsrfToken } from "../lib/csrf";
import { sameOrigin, trustedAuthHeaders } from "../lib/forms";
import { jsonError } from "../lib/http";
import { isPrivateHostname } from "../oauth-network";
import { createApprovedUser, revokeUserAccess } from "../services/accounts";
import { recordAdminAudit } from "../services/admin-audit";

function isAllowedRedirectUri(value: string) {
  try {
    const url = new URL(value);
    if (url.username || url.password || url.hash) return false;
    if (url.protocol === "https:") return true;
    if (url.protocol !== "http:") return false;
    return (
      url.hostname === "localhost" ||
      url.hostname === "127.0.0.1" ||
      url.hostname === "[::1]"
    );
  } catch {
    return false;
  }
}

function isPublicHttpsUrl(value: string) {
  try {
    const url = new URL(value);
    if (url.username || url.password || url.hash) return false;
    return url.protocol === "https:" && !isPrivateHostname(url.hostname);
  } catch {
    return false;
  }
}

const redirectUriString = z
  .string()
  .refine(isAllowedRedirectUri, "Expected https:// or loopback http:// without credentials or a fragment");

const publicHttpsUrl = z
  .string()
  .refine(isPublicHttpsUrl, "Expected a public https URL without credentials or a fragment");

const createUserSchema = z.object({
  email: z.string().email(),
  password: z.string().min(8).max(200),
  name: z.string().min(1).max(200),
  role: z.enum(["admin", "user"]).optional(),
});

const updateUserSchema = z.object({
  role: z.enum(["admin", "user"]).optional(),
  banned: z.boolean().optional(),
  banReason: z.string().max(500).optional(),
});

const seedSchema = z.object({
  exercises: z.array(z.unknown()).max(5000).optional(),
  url: publicHttpsUrl.optional(),
});

const clientSchema = z.object({
  clientId: z.string().min(3).max(200),
  name: z.string().min(1).max(200),
  redirectUris: z.array(redirectUriString).min(1).max(20),
  scopes: z.array(z.string()).optional(),
});

function safeEqual(a: string, b: string) {
  const left = new TextEncoder().encode(a);
  const right = new TextEncoder().encode(b);
  let diff = left.length ^ right.length;
  const length = Math.max(left.length, right.length);
  for (let index = 0; index < length; index += 1) {
    diff |= (left[index] ?? 0) ^ (right[index] ?? 0);
  }
  return diff === 0;
}

function publicUser(row: {
  id: string;
  email: string;
  name: string;
  role: string | null;
  banned: boolean | null;
  banReason?: string | null;
  createdAt: Date | number | null;
  approvalStatus?: string | null;
}) {
  return {
    id: row.id,
    email: row.email,
    name: row.name,
    role: row.role ?? "user",
    banned: Boolean(row.banned),
    banReason: row.banReason ?? null,
    approvalStatus:
      row.approvalStatus ??
      userState({
        role: row.role,
        banned: row.banned,
        banReason: row.banReason,
      }),
    createdAt: row.createdAt instanceof Date ? row.createdAt.getTime() : row.createdAt,
  };
}

async function requireAdminSession(c: Context<AppBindings>) {
  if (!sameOrigin(c)) {
    return {
      response: jsonError(c, 403, "FORBIDDEN", "Cross-origin requests are not allowed."),
    };
  }
  const session = await getAuth(c.env).api.getSession({ headers: c.req.raw.headers });
  if (!session) {
    return { response: jsonError(c, 401, "UNAUTHORIZED", "A session is required.") };
  }
  if (!isAdminRole((session.user as { role?: string | null }).role)) {
    return {
      response: jsonError(c, 403, "FORBIDDEN", "The admin role is required."),
    };
  }
  c.set("adminUser", {
    id: session.user.id,
    email: session.user.email,
    name: session.user.name,
    role: (session.user as { role?: string | null }).role ?? null,
  });
  return { session };
}

/**
 * The JSON admin API authenticates with the Better Auth session cookie, so it
 * needs the same double-submit CSRF token as the SSR forms. A client first
 * calls `GET /admin/csrf` (safe, session-only) and sends the returned token in
 * `X-CSRF-Token` on every unsafe request.
 */
async function adminOnly(c: Context<AppBindings>, next: Next) {
  const guard = await requireAdminSession(c);
  if ("response" in guard) return guard.response;
  const safeMethod = ["GET", "HEAD", "OPTIONS"].includes(c.req.method);
  if (!safeMethod && !csrfTokenIsValid(c, c.req.header("x-csrf-token") ?? "")) {
    return jsonError(c, 403, "FORBIDDEN", "A valid CSRF token is required.");
  }
  await next();
}

async function countActiveAdmins(db: ReturnType<typeof createDb>) {
  const rows = await db
    .select({ value: count() })
    .from(user)
    .where(and(like(user.role, "%admin%"), eq(user.banned, false)));
  return Number(rows[0]?.value ?? 0);
}

async function userWithApproval(db: ReturnType<typeof createDb>, id: string) {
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
    .where(eq(user.id, id))
    .limit(1);
  return rows[0] ?? null;
}

export const adminRoutes = new Hono<AppBindings>();

for (const path of ["/users", "/users/*", "/seed-exercises", "/oauth-clients"]) {
  adminRoutes.use(path, adminOnly);
}

adminRoutes.get("/csrf", async (c) => {
  const guard = await requireAdminSession(c);
  if ("response" in guard) return guard.response;
  return c.json({ ok: true, token: issueCsrfToken(c) });
});

adminRoutes.post("/bootstrap", async (c) => {
  const expected = c.env.ADMIN_BOOTSTRAP_TOKEN ?? "";
  if (!expected) {
    return jsonError(c, 500, "NOT_CONFIGURED", "ADMIN_BOOTSTRAP_TOKEN is not set.");
  }
  if (!safeEqual(c.req.header("X-Bootstrap-Token") ?? "", expected)) {
    return jsonError(c, 403, "FORBIDDEN", "Invalid bootstrap token.");
  }

  const db = createDb(c.env.DB);
  const rows = await db.select({ value: count() }).from(user);
  if (Number(rows[0]?.value ?? 0) > 0) {
    return jsonError(c, 409, "ALREADY_BOOTSTRAPPED", "Users already exist.");
  }

  const body = createUserSchema.parse({ ...(await c.req.json()), role: "admin" });
  const created = await createApprovedUser(
    c.env,
    { email: body.email, password: body.password, name: body.name, role: "admin" },
    null,
  );
  const row = await userWithApproval(db, created.id);
  await recordAdminAudit(db, {
    action: "admin.bootstrap",
    targetType: "system",
    targetId: created.id,
    detail: { email: body.email },
    ipAddress: c.req.header("cf-connecting-ip") ?? null,
  });
  return c.json({ ok: true, user: publicUser(row ?? (created as never)) }, 201);
});

adminRoutes.post("/users", async (c) => {
  const body = createUserSchema.parse(await c.req.json());
  const admin = c.get("adminUser");
  const created = await createApprovedUser(
    c.env,
    {
      email: body.email,
      password: body.password,
      name: body.name,
      role: body.role ?? "user",
    },
    admin?.id ?? null,
  );
  const db = createDb(c.env.DB);
  const row = await userWithApproval(db, created.id);
  await recordAdminAudit(db, {
    actorUserId: admin?.id ?? null,
    action: "user.create",
    targetType: "user",
    targetId: created.id,
    detail: { role: body.role ?? "user" },
    ipAddress: c.req.header("cf-connecting-ip") ?? null,
  });
  return c.json({ ok: true, user: publicUser(row ?? (created as never)) }, 201);
});

adminRoutes.get("/users", async (c) => {
  const rows = await createDb(c.env.DB)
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
    .orderBy(user.createdAt);
  return c.json({ ok: true, items: rows.map(publicUser) });
});

adminRoutes.patch("/users/:id", async (c) => {
  const id = c.req.param("id");
  const body = updateUserSchema.parse(await c.req.json());
  const auth = getAuth(c.env);
  const headers = trustedAuthHeaders(c);
  const admin = c.get("adminUser");
  const db = createDb(c.env.DB);
  const target = await userWithApproval(db, id);
  if (!target) return jsonError(c, 404, "NOT_FOUND", "User not found.");

  if (body.role === "user" && isAdminRole(target.role)) {
    if (id === admin?.id) {
      return jsonError(c, 400, "FORBIDDEN", "You cannot remove your own admin role.");
    }
    if ((await countActiveAdmins(db)) <= 1) {
      return jsonError(c, 400, "FORBIDDEN", "The last active administrator is protected.");
    }
  }

  if (body.banned === true) {
    if (id === admin?.id) {
      return jsonError(c, 400, "FORBIDDEN", "You cannot ban your own account.");
    }
    if (isAdminRole(target.role) && (await countActiveAdmins(db)) <= 1) {
      return jsonError(c, 400, "FORBIDDEN", "The last active administrator is protected.");
    }
  }

  if (body.banned === false && (target.approvalStatus === "pending" || target.approvalStatus === "rejected")) {
    return jsonError(
      c,
      409,
      "INVALID_INPUT",
      "A pending registration must be approved through the admin panel.",
    );
  }

  if (body.role) {
    await auth.api.setRole({ body: { userId: id, role: body.role }, headers });
  }

  if (body.banned === true) {
    await auth.api.banUser({
      body: { userId: id, ...(body.banReason ? { banReason: body.banReason } : {}) },
      headers,
    });
    // Better Auth revokes sessions but not OAuth grants: a banned user could
    // otherwise keep refreshing an access token for the refresh token's TTL.
    await revokeUserAccess(db, id);
  } else if (body.banned === false) {
    await auth.api.unbanUser({ body: { userId: id }, headers });
  }

  const row = await userWithApproval(db, id);
  if (!row) return jsonError(c, 404, "NOT_FOUND", "User not found.");
  await recordAdminAudit(db, {
    actorUserId: admin?.id ?? null,
    action: body.role
      ? "user.role"
      : body.banned === true
        ? "user.ban"
        : body.banned === false
          ? "user.unban"
          : "user.update",
    targetType: "user",
    targetId: id,
    detail: {
      ...(body.role ? { role: body.role } : {}),
      ...(body.banned !== undefined ? { banned: body.banned } : {}),
    },
    ipAddress: c.req.header("cf-connecting-ip") ?? null,
  });
  return c.json({ ok: true, user: publicUser(row) });
});

adminRoutes.post("/seed-exercises", async (c) => {
  const parsed = seedSchema.parse(await c.req.json().catch(() => ({})));
  let dataset: DatasetExercise[] | undefined;

  if (parsed.exercises) {
    dataset = parsed.exercises as DatasetExercise[];
  } else if (parsed.url) {
    const response = await fetch(parsed.url, { redirect: "manual" });
    if (response.status >= 300 && response.status < 400) {
      return jsonError(c, 502, "FETCH_FAILED", "Redirects are not allowed during import.");
    }
    if (!response.ok) {
      return jsonError(c, 502, "FETCH_FAILED", `HTTP ${response.status}`);
    }
    dataset = (await response.json()) as DatasetExercise[];
  }

  if (!dataset) {
    return jsonError(
      c,
      400,
      "INVALID_INPUT",
      "Pass exercises or url. Use npm run seed for the full catalog.",
    );
  }
  if (!Array.isArray(dataset) || dataset.length === 0 || dataset.length > 5000) {
    return jsonError(c, 400, "INVALID_INPUT", "Invalid catalog.");
  }

  const db = createDb(c.env.DB);
  const stats = await seedDataset(db, dataset);
  await recordAdminAudit(db, {
    actorUserId: c.get("adminUser")?.id ?? null,
    action: "catalog.seed",
    targetType: "system",
    detail: stats as unknown as Record<string, unknown>,
    ipAddress: c.req.header("cf-connecting-ip") ?? null,
  });
  return c.json({ ok: true, ...stats });
});

adminRoutes.get("/oauth-clients", async (c) => {
  const rows = await createDb(c.env.DB)
    .select()
    .from(oauthClient)
    .orderBy(oauthClient.createdAt);
  return c.json({
    ok: true,
    items: rows.map((row) => ({
      clientId: row.clientId,
      name: row.name,
      redirectUris: row.redirectUris,
      scopes: row.scopes,
      disabled: Boolean(row.disabled),
      createdAt: row.createdAt instanceof Date ? row.createdAt.getTime() : row.createdAt,
    })),
  });
});

adminRoutes.post("/oauth-clients", async (c) => {
  const body = clientSchema.parse(await c.req.json());
  const auth = getAuth(c.env);
  await auth.$context;
  const db = createDb(c.env.DB);
  const resources = [
    { identifier: mcpResource(c.env), name: "Gymlog MCP" },
    { identifier: apiResource(c.env), name: "Gymlog sync API" },
  ] as const;

  for (const resource of resources) {
    await db
      .insert(oauthResource)
      .values({
        id: crypto.randomUUID(),
        identifier: resource.identifier,
        name: resource.name,
        accessTokenTtl: 60 * 60,
        refreshTokenTtl: 30 * 24 * 60 * 60,
        allowedScopes: [...MCP_SCOPES],
        disabled: false,
        policyVersion: 1,
        createdAt: new Date(),
        updatedAt: new Date(),
      })
      .onConflictDoNothing();
  }

  const scopes = body.scopes ?? [...OAUTH_SCOPES];
  const existing = await db
    .select()
    .from(oauthClient)
    .where(eq(oauthClient.clientId, body.clientId))
    .limit(1);

  if (existing[0]) {
    await db
      .update(oauthClient)
      .set({ name: body.name, redirectUris: body.redirectUris, scopes, updatedAt: new Date() })
      .where(eq(oauthClient.clientId, body.clientId));
  } else {
    await db.insert(oauthClient).values({
      id: crypto.randomUUID(),
      clientId: body.clientId,
      clientSecret: null,
      name: body.name,
      redirectUris: body.redirectUris,
      scopes,
      tokenEndpointAuthMethod: "none",
      applicationType: "web",
      grantTypes: ["authorization_code", "refresh_token"],
      responseTypes: ["code"],
      requirePKCE: true,
      disabled: false,
      skipConsent: false,
      createdAt: new Date(),
      updatedAt: new Date(),
    });
  }

  for (const resource of resources) {
    const existingLink = await db
      .select({ id: oauthClientResource.id })
      .from(oauthClientResource)
      .where(
        and(
          eq(oauthClientResource.clientId, body.clientId),
          eq(oauthClientResource.resourceId, resource.identifier),
        ),
      )
      .limit(1);
    if (!existingLink.length) {
      await db.insert(oauthClientResource).values({
        id: crypto.randomUUID(),
        clientId: body.clientId,
        resourceId: resource.identifier,
        createdAt: new Date(),
      });
    }
  }

  await recordAdminAudit(db, {
    actorUserId: c.get("adminUser")?.id ?? null,
    action: "oauth-client.upsert",
    targetType: "oauth-client",
    targetId: body.clientId,
    detail: { redirectUris: body.redirectUris, scopes },
    ipAddress: c.req.header("cf-connecting-ip") ?? null,
  });
  return c.json({
    ok: true,
    client: { clientId: body.clientId, name: body.name, redirectUris: body.redirectUris, scopes },
  });
});
