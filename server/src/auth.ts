import { cimd } from "@better-auth/cimd";
import { mcp } from "@better-auth/mcp";
import { betterAuth } from "better-auth";
import { drizzleAdapter } from "better-auth/adapters/drizzle";
import { admin, jwt } from "better-auth/plugins";
import type { BetterAuthOptions } from "better-auth/types";
import { createDb } from "./db";
import * as authSchema from "./db/auth-schema";
import { apiResource, baseUrl, mcpResource, type AuthEnv, type Env } from "./env";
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

export function buildAuthOptions(env: AuthEnv) {
  const base = baseUrl(env);
  return {
    baseURL: base,
    secret: env.BETTER_AUTH_SECRET,
    trustedOrigins: [env.APP_ORIGIN, base],
    emailAndPassword: {
      enabled: true,
      disableSignUp: true,
    },
    session: {
      expiresIn: 60 * 60 * 24 * 7,
      updateAge: 60 * 60 * 24,
    },
    advanced: {
      ipAddress: {
        ipAddressHeaders: ["cf-connecting-ip"],
      },
    },
    disabledPaths: ["/token"],
    plugins: [
      admin({
        defaultRole: "user",
        adminRoles: ["admin"],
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

export function createAuth(env: Env) {
  const db = createDb(env.DB);
  return betterAuth({
    ...buildAuthOptions(env),
    database: drizzleAdapter(db, {
      provider: "sqlite",
      schema: authSchema,
    }),
  });
}

const instances = new WeakMap<D1Database, Map<string, GymlogAuth>>();

/** One Better Auth instance per isolate and configuration. */
export function getAuth(env: Env) {
  const key = [baseUrl(env), env.APP_ORIGIN, env.BETTER_AUTH_SECRET].join("|");
  let byKey = instances.get(env.DB);
  if (!byKey) {
    byKey = new Map();
    instances.set(env.DB, byKey);
  }
  const existing = byKey.get(key);
  if (existing) return existing;
  const auth = createAuth(env);
  byKey.set(key, auth);
  return auth;
}
