import { betterAuth } from "better-auth";
import { drizzleAdapter } from "better-auth/adapters/drizzle";
import type { Env } from "./env";
import { buildAuthOptions } from "./auth-options";
import { createDb } from "./db";
import * as authSchema from "./db/auth-schema";

export type GymlogAuth = ReturnType<typeof createAuth>;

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

export const authSchemaTables = authSchema;
