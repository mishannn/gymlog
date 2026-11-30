import { cimd } from "@better-auth/cimd";
import { mcp } from "@better-auth/mcp";
import { admin, jwt } from "better-auth/plugins";
import type { BetterAuthOptions } from "better-auth/types";
import type { Env } from "./env";
import { fetchClientMetadataResource } from "./oauth-network";

export const MCP_SCOPES = ["gymlog:read", "gymlog:write"] as const;
export const OAUTH_SCOPES = [
  "openid",
  "profile",
  "email",
  "offline_access",
  ...MCP_SCOPES,
] as const;

export function buildAuthPlugins(env: Pick<Env, "MCP_RESOURCE" | "API_RESOURCE">) {
  return [
    admin({
      defaultRole: "user",
      adminRoles: ["admin"],
    }),
    jwt({ disableSettingJwtHeader: true }),
    mcp({
      loginPage: "/sign-in",
      consentPage: "/consent",
      resource: env.MCP_RESOURCE,
      scopes: [...OAUTH_SCOPES],
      resources: [
        {
          identifier: env.API_RESOURCE,
          name: "Gymlog sync API",
          accessTokenTtl: 60 * 60,
          refreshTokenTtl: 30 * 24 * 60 * 60,
          allowedScopes: [...MCP_SCOPES],
        },
      ],
      accessTokenExpiresIn: 60 * 60,
      refreshTokenExpiresIn: 30 * 24 * 60 * 60,
      // User sign-up stays closed (`disableSignUp`), but dynamic client
      // registration is on: MCP clients whose callback is not a loopback URI
      // (e.g. a hosted OpenCode at https://opencode.solamen.dev/...) cannot use
      // CIMD, and OpenCode then falls back to RFC 7591. Every registration
      // still ends at our /sign-in + /consent with the fixed scopes below.
      allowDynamicClientRegistration: true,
      allowUnauthenticatedClientRegistration: true,
      // Local development only: the SPA is a web client, and Web clients are
      // otherwise forbidden from loopback redirect URIs.
      allowInsecureRedirectUri: (url) =>
        url.protocol === "http:" &&
        (url.hostname === "localhost" ||
          url.hostname === "127.0.0.1" ||
          url.hostname === "[::1]"),
    }),
    cimd({
      metadataProfile: "mcp-2026-07-28",
      fetchClientMetadataResource,
      isMetadataDocumentUrlAllowed: (clientIdUrl) => {
        try {
          const url = new URL(clientIdUrl);
          return url.protocol === "https:";
        } catch {
          return false;
        }
      },
    }),
  ];
}

export function buildAuthOptions(
  env: Pick<Env, "MCP_RESOURCE" | "API_RESOURCE" | "BETTER_AUTH_URL" | "APP_ORIGIN" | "BETTER_AUTH_SECRET">,
) {
  const options = {
    baseURL: env.BETTER_AUTH_URL,
    secret: env.BETTER_AUTH_SECRET,
    trustedOrigins: [env.APP_ORIGIN, env.BETTER_AUTH_URL],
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
    plugins: buildAuthPlugins(env),
  } satisfies BetterAuthOptions;
  return options;
}
