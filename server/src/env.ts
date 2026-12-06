/**
 * Worker configuration.
 *
 * Only values that cannot be derived live here. The MCP and sync resource
 * identifiers are always `<BETTER_AUTH_URL>/mcp` and `<BETTER_AUTH_URL>/api`,
 * so they are computed instead of being duplicated in `wrangler.jsonc`,
 * `.dev.vars` and the test bindings.
 */
export interface Env {
  DB: D1Database;
  BETTER_AUTH_URL: string;
  APP_ORIGIN: string;
  BETTER_AUTH_SECRET: string;
  ADMIN_BOOTSTRAP_TOKEN: string;
}

/** Everything Better Auth needs; scripts and tests can build this without D1. */
export type AuthEnv = Pick<Env, "BETTER_AUTH_URL" | "APP_ORIGIN" | "BETTER_AUTH_SECRET">;

export type AdminUser = {
  id: string;
  email: string;
  name: string;
  role: string | null;
};

export type AppBindings = {
  Bindings: Env;
  Variables: {
    adminUser?: AdminUser;
  };
};

export const baseUrl = (env: Pick<Env, "BETTER_AUTH_URL">) =>
  env.BETTER_AUTH_URL.replace(/\/+$/, "");

export const mcpResource = (env: Pick<Env, "BETTER_AUTH_URL">) => `${baseUrl(env)}/mcp`;

export const apiResource = (env: Pick<Env, "BETTER_AUTH_URL">) => `${baseUrl(env)}/api`;
