import { and, count, eq } from "drizzle-orm";
import type { Context } from "hono";
import { Hono } from "hono";
import { z } from "zod";
import type { AppBindings } from "../env";
import { getAuth } from "../auth-instance";
import { createDb } from "../db";
import {
  oauthAccessToken,
  oauthClient,
  oauthClientResource,
  oauthConsent,
  oauthRefreshToken,
  oauthResource,
  user,
} from "../db/auth-schema";
import { seedDataset } from "../catalog/seed";
import type { DatasetExercise } from "../catalog/reference";
import { MCP_SCOPES, OAUTH_SCOPES } from "../auth-options";
import { isPrivateHostname } from "../oauth-network";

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
  .refine(isAllowedRedirectUri, "Нужен https:// или loopback http:// без credentials и fragment");

const publicHttpsUrl = z
  .string()
  .refine(isPublicHttpsUrl, "Нужен публичный https URL без credentials и fragment");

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

async function requireAdmin(c: Context<AppBindings>) {
  const auth = getAuth(c.env);
  const session = await auth.api.getSession({ headers: c.req.raw.headers });
  if (!session) {
    return { error: c.json({ ok: false, error: { code: "UNAUTHORIZED", message: "Нужна сессия." } }, 401) };
  }
  if ((session.user as { role?: string }).role !== "admin") {
    return { error: c.json({ ok: false, error: { code: "FORBIDDEN", message: "Нужна роль admin." } }, 403) };
  }
  return { auth, session };
}

function publicUser(row: {
  id: string;
  email: string;
  name: string;
  role: string | null;
  banned: boolean | null;
  createdAt: Date | number | null;
}) {
  return {
    id: row.id,
    email: row.email,
    name: row.name,
    role: row.role ?? "user",
    banned: Boolean(row.banned),
    createdAt: row.createdAt instanceof Date ? row.createdAt.getTime() : row.createdAt,
  };
}

export const adminRoutes = new Hono<AppBindings>();

adminRoutes.post("/bootstrap", async (c) => {
  const token = c.req.header("X-Bootstrap-Token") ?? "";
  const expected = c.env.ADMIN_BOOTSTRAP_TOKEN ?? "";
  if (!expected) {
    return c.json({ ok: false, error: { code: "NOT_CONFIGURED", message: "ADMIN_BOOTSTRAP_TOKEN не задан." } }, 500);
  }
  if (!safeEqual(token, expected)) {
    return c.json({ ok: false, error: { code: "FORBIDDEN", message: "Неверный bootstrap-токен." } }, 403);
  }
  const db = createDb(c.env.DB);
  const rows = await db.select({ value: count() }).from(user);
  if (Number(rows[0]?.value ?? 0) > 0) {
    return c.json({ ok: false, error: { code: "ALREADY_BOOTSTRAPPED", message: "Пользователи уже есть." } }, 409);
  }
  const body = createUserSchema.parse({ ...(await c.req.json()), role: "admin" });
  const auth = getAuth(c.env);
  const created = await auth.api.createUser({
    body: { email: body.email, password: body.password, name: body.name, role: "admin" },
  });
  return c.json({ ok: true, user: publicUser(created.user as never) }, 201);
});

adminRoutes.post("/users", async (c) => {
  const guard = await requireAdmin(c);
  if ("error" in guard) return guard.error;
  const body = createUserSchema.parse(await c.req.json());
  const created = await guard.auth.api.createUser({
    body: {
      email: body.email,
      password: body.password,
      name: body.name,
      role: body.role ?? "user",
    },
  });
  return c.json({ ok: true, user: publicUser(created.user as never) }, 201);
});

adminRoutes.get("/users", async (c) => {
  const guard = await requireAdmin(c);
  if ("error" in guard) return guard.error;
  const db = createDb(c.env.DB);
  const rows = await db.select().from(user).orderBy(user.createdAt);
  return c.json({ ok: true, items: rows.map(publicUser) });
});

adminRoutes.patch("/users/:id", async (c) => {
  const guard = await requireAdmin(c);
  if ("error" in guard) return guard.error;
  const id = c.req.param("id");
  const body = updateUserSchema.parse(await c.req.json());
  const headers = c.req.raw.headers;
  if (body.role) {
    await guard.auth.api.setRole({ body: { userId: id, role: body.role }, headers });
  }
  if (body.banned === true) {
    await guard.auth.api.banUser({
      body: { userId: id, ...(body.banReason ? { banReason: body.banReason } : {}) },
      headers,
    });
    // Better Auth revokes sessions but not OAuth grants: a banned user could
    // otherwise keep refreshing an access token for the refresh token's TTL.
    const db = createDb(c.env.DB);
    await db.delete(oauthAccessToken).where(eq(oauthAccessToken.userId, id));
    await db.delete(oauthRefreshToken).where(eq(oauthRefreshToken.userId, id));
    await db.delete(oauthConsent).where(eq(oauthConsent.userId, id));
  } else if (body.banned === false) {
    await guard.auth.api.unbanUser({ body: { userId: id }, headers });
  }
  const db = createDb(c.env.DB);
  const rows = await db.select().from(user).where(eq(user.id, id)).limit(1);
  if (!rows[0]) return c.json({ ok: false, error: { code: "NOT_FOUND", message: "Пользователь не найден." } }, 404);
  return c.json({ ok: true, user: publicUser(rows[0]) });
});

adminRoutes.post("/seed-exercises", async (c) => {
  const guard = await requireAdmin(c);
  if ("error" in guard) return guard.error;
  const parsed = seedSchema.parse(await c.req.json().catch(() => ({})));
  let dataset: DatasetExercise[] | undefined;
  if (parsed.exercises) {
    dataset = parsed.exercises as DatasetExercise[];
  } else if (parsed.url) {
    const response = await fetch(parsed.url, { redirect: "manual" });
    if (response.status >= 300 && response.status < 400) {
      return c.json(
        { ok: false, error: { code: "FETCH_FAILED", message: "Редиректы при импорте запрещены." } },
        502,
      );
    }
    if (!response.ok) {
      return c.json({ ok: false, error: { code: "FETCH_FAILED", message: `HTTP ${response.status}` } }, 502);
    }
    dataset = (await response.json()) as DatasetExercise[];
  }
  if (!dataset) {
    return c.json(
      {
        ok: false,
        error: {
          code: "INVALID_INPUT",
          message: "Передай exercises или url. Для полного каталога используй npm run seed.",
        },
      },
      400,
    );
  }
  if (!Array.isArray(dataset) || dataset.length === 0 || dataset.length > 5000) {
    return c.json({ ok: false, error: { code: "INVALID_INPUT", message: "Некорректный каталог." } }, 400);
  }
  const stats = await seedDataset(createDb(c.env.DB), dataset);
  return c.json({ ok: true, ...stats });
});

adminRoutes.get("/oauth-clients", async (c) => {
  const guard = await requireAdmin(c);
  if ("error" in guard) return guard.error;
  const db = createDb(c.env.DB);
  const rows = await db.select().from(oauthClient).orderBy(oauthClient.createdAt);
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
  const guard = await requireAdmin(c);
  if ("error" in guard) return guard.error;
  const body = clientSchema.parse(await c.req.json());
  const auth = guard.auth;
  await auth.$context;
  const db = createDb(c.env.DB);

  for (const [identifier, name] of [
    [c.env.MCP_RESOURCE, "Gymlog MCP"],
    [c.env.API_RESOURCE, "Gymlog sync API"],
  ] as const) {
    await db
      .insert(oauthResource)
      .values({
        id: crypto.randomUUID(),
        identifier,
        name,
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
  const existing = await db.select().from(oauthClient).where(eq(oauthClient.clientId, body.clientId)).limit(1);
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
  for (const resourceId of [c.env.MCP_RESOURCE, c.env.API_RESOURCE]) {
    const existingLink = await db
      .select({ id: oauthClientResource.id })
      .from(oauthClientResource)
      .where(
        and(
          eq(oauthClientResource.clientId, body.clientId),
          eq(oauthClientResource.resourceId, resourceId),
        ),
      )
      .limit(1);
    if (!existingLink.length) {
      await db.insert(oauthClientResource).values({
        id: crypto.randomUUID(),
        clientId: body.clientId,
        resourceId,
        createdAt: new Date(),
      });
    }
  }
  return c.json({
    ok: true,
    client: { clientId: body.clientId, name: body.name, redirectUris: body.redirectUris, scopes },
  });
});
