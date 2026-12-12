import { cimd } from "@better-auth/cimd";
import { mcp } from "@better-auth/mcp";
import { betterAuth } from "better-auth";
import { APIError } from "better-auth/api";
import { drizzleAdapter } from "better-auth/adapters/drizzle";
import { admin, jwt } from "better-auth/plugins";
import type { BetterAuthOptions } from "better-auth/types";
import { eq } from "drizzle-orm";
import { createDb, type GymlogDb } from "./db";
import * as authSchema from "./db/auth-schema";
import { userApproval } from "./db/schema";
import { apiResource, baseUrl, mcpResource, type AuthEnv, type Env } from "./env";
import { PENDING_APPROVAL_REASON } from "./lib/approval";
import { fetchClientMetadataResource } from "./oauth-network";

export const SCOPES = {
  read: "gymlog:read",
  write: "gymlog:write",
} as const;

export const MCP_SCOPES = [SCOPES.read, SCOPES.write] as const;

export const OAUTH_SCOPES = [
  "openid",
  "profile",
  "email",
  "offline_access",
  ...MCP_SCOPES,
] as const;

export type GymlogAuth = ReturnType<typeof createAuth>;

const isLoopbackHttpUrl = (url: URL) =>
  url.protocol === "http:" &&
  (url.hostname === "localhost" || url.hostname === "127.0.0.1" || url.hostname === "[::1]");

export function buildAuthOptions(env: AuthEnv, db?: GymlogDb) {
  const base = baseUrl(env);
  return {
    baseURL: base,
    secret: env.BETTER_AUTH_SECRET,
    trustedOrigins: [env.APP_ORIGIN, base],
    emailAndPassword: {
      enabled: true,
      // Product registration is our own approval-first route; Better Auth's
      // built-in sign-up stays closed so it cannot bypass the queue.
      disableSignUp: true,
      minPasswordLength: 8,
      maxPasswordLength: 200,
    },
    session: {
      expiresIn: 60 * 60 * 24 * 7,
      updateAge: 60 * 60 * 24,
    },
    // Defense in depth: every user created by a path we do not control starts
    // banned (pending). Administrator-created accounts are explicitly
    // approved by `createApprovedUser`.
    databaseHooks: {
      user: {
        create: {
          before: async (user) => ({
            data: {
              ...user,
              banned: true,
              banReason: PENDING_APPROVAL_REASON,
            },
          }),
        },
      },
      ...(db
        ? {
            session: {
              create: {
                before: async (session: { userId: string }) => {
                  const rows = await db
                    .select({ status: userApproval.status })
                    .from(userApproval)
                    .where(eq(userApproval.userId, session.userId))
                    .limit(1);
                  const approval = rows[0];
                  if (approval && approval.status !== "approved") {
                    throw APIError.from("FORBIDDEN", {
                      code: "ACCOUNT_PENDING_APPROVAL",
                      message: "Invalid email or password.",
                    });
                  }
                },
              },
            },
          }
        : {}),
    },
    // The built-in limiter is isolate memory in Workers; the database limiter in
    // `services/rate-limit.ts` supplies the durable, escalating lockout.
    // The generous sign-in rule overrides Better Auth's 3/10s default so the
    // durable policy below is the one users actually see.
    rateLimit: {
      enabled: true,
      window: 60,
      max: 300,
      storage: "memory" as const,
      customRules: {
        "/sign-in/*": { window: 60, max: 60 },
        "/sign-up/*": { window: 300, max: 10 },
        "/oauth2/token": { window: 60, max: 120 },
      },
    },
    advanced: {
      ipAddress: {
        ipAddressHeaders: ["cf-connecting-ip"],
      },
      ...(base.startsWith("https://") ? { useSecureCookies: true } : {}),
    },
    disabledPaths: ["/token"],
    plugins: [
      admin({
        defaultRole: "user",
        adminRoles: ["admin"],
        // Do not reveal whether an address exists or was banned after a
        // correct password; the form always shows the same message.
        bannedUserMessage: "Invalid email or password.",
      }),
      jwt({ disableSettingJwtHeader: true }),
      mcp({
        loginPage: "/sign-in",
        consentPage: "/consent",
        resource: mcpResource(env),
        scopes: [...OAUTH_SCOPES],
        resources: [
          {
            identifier: apiResource(env),
            name: "Gymlog sync API",
            accessTokenTtl: 60 * 60,
            refreshTokenTtl: 30 * 24 * 60 * 60,
            allowedScopes: [...MCP_SCOPES],
          },
        ],
        accessTokenExpiresIn: 60 * 60,
        refreshTokenExpiresIn: 30 * 24 * 60 * 60,
        // No open client registration: clients are the pre-registered SPA,
        // CIMD clients, or a client an admin creates with `POST /admin/oauth-clients`.
        allowDynamicClientRegistration: false,
        // Local development only: the SPA is a web client, and web clients are
        // otherwise forbidden from loopback redirect URIs.
        allowInsecureRedirectUri: isLoopbackHttpUrl,
      }),
      cimd({
        metadataProfile: "mcp-2026-07-28",
        fetchClientMetadataResource,
        isMetadataDocumentUrlAllowed: (clientIdUrl) => {
          try {
            return new URL(clientIdUrl).protocol === "https:";
          } catch {
            return false;
          }
        },
      }),
    ],
  } satisfies BetterAuthOptions;
}

export function createAuth(env: Env, db = createDb(env.DB ?? env.DATABASE_URL)) {
  return betterAuth({
    ...buildAuthOptions(env, db),
    database: drizzleAdapter(db, {
      provider: "pg",
      schema: authSchema,
    }),
  });
}

const instances = new Map<GymlogDb, Map<string, GymlogAuth>>();

/** One Better Auth instance per isolate, database client and configuration. */
export function getAuth(env: Env) {
  const db = createDb(env.DB ?? env.DATABASE_URL);
  const key = [baseUrl(env), env.APP_ORIGIN, env.BETTER_AUTH_SECRET].join("|");
  let byKey = instances.get(db);
  if (!byKey) {
    byKey = new Map();
    instances.set(db, byKey);
  }
  const existing = byKey.get(key);
  if (existing) return existing;
  const auth = createAuth(env, db);
  byKey.set(key, auth);
  return auth;
}
