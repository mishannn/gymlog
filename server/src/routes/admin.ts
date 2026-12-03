import { and, count, eq } from "drizzle-orm";
import type { Context, Next } from "hono";
import { Hono } from "hono";
import { z } from "zod";
import { getAuth, MCP_SCOPES, OAUTH_SCOPES } from "../auth";
import type { DatasetExercise } from "../catalog/reference";
import { seedDataset } from "../catalog/seed";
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
import { apiResource, mcpResource, type AppBindings } from "../env";
import { jsonError } from "../lib/http";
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

async function adminOnly(c: Context<AppBindings>, next: Next) {
  const session = await getAuth(c.env).api.getSession({ headers: c.req.raw.headers });
  if (!session) return jsonError(c, 401, "UNAUTHORIZED", "A session is required.");
  if ((session.user as { role?: string }).role !== "admin") {
    return jsonError(c, 403, "FORBIDDEN", "The admin role is required.");
  }
  await next();
}

export const adminRoutes = new Hono<AppBindings>();

for (const path of ["/users", "/users/*", "/seed-exercises", "/oauth-clients"]) {
  adminRoutes.use(path, adminOnly);
}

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
  const created = await getAuth(c.env).api.createUser({
    body: { email: body.email, password: body.password, name: body.name, role: "admin" },
  });
  return c.json({ ok: true, user: publicUser(created.user as never) }, 201);
});

adminRoutes.post("/users", async (c) => {
  const body = createUserSchema.parse(await c.req.json());
  const created = await getAuth(c.env).api.createUser({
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
  const rows = await createDb(c.env.DB).select().from(user).orderBy(user.createdAt);
  return c.json({ ok: true, items: rows.map(publicUser) });
});

adminRoutes.patch("/users/:id", async (c) => {
  const id = c.req.param("id");
  const body = updateUserSchema.parse(await c.req.json());
  const auth = getAuth(c.env);
  const headers = c.req.raw.headers;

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
    const db = createDb(c.env.DB);
    await db.delete(oauthAccessToken).where(eq(oauthAccessToken.userId, id));
    await db.delete(oauthRefreshToken).where(eq(oauthRefreshToken.userId, id));
    await db.delete(oauthConsent).where(eq(oauthConsent.userId, id));
  } else if (body.banned === false) {
    await auth.api.unbanUser({ body: { userId: id }, headers });
  }

  const rows = await createDb(c.env.DB).select().from(user).where(eq(user.id, id)).limit(1);
  if (!rows[0]) return jsonError(c, 404, "NOT_FOUND", "User not found.");
  return c.json({ ok: true, user: publicUser(rows[0]) });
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

  const stats = await seedDataset(createDb(c.env.DB), dataset);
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

  return c.json({
    ok: true,
    client: { clientId: body.clientId, name: body.name, redirectUris: body.redirectUris, scopes },
  });
});
