/**
 * Test harness: the Worker app runs on Node with an in-memory PostgreSQL
 * (PGlite). Every test file gets its own database, so the suite does not
 * depend on a Neon branch or an external service.
 */
import { PGlite } from "@electric-sql/pglite";
import { drizzle } from "drizzle-orm/pglite";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import app from "../src/index";
import * as schema from "../src/db/schema";
import type { Env } from "../src/env";

const pglite = new PGlite();
const db = drizzle(pglite, { schema });

export const env: Env & { DB: typeof db } = {
  DATABASE_URL: "pglite://test",
  DB: db,
  BETTER_AUTH_URL: "https://example.com",
  APP_ORIGIN: "https://mishannn.github.io",
  APP_HOME_URL: "https://mishannn.github.io/gymlog/",
  BETTER_AUTH_SECRET: "test-secret-at-least-32-characters-long",
  ADMIN_BOOTSTRAP_TOKEN: "test-bootstrap-token",
};

export const SELF = {
  fetch(input: RequestInfo | URL, init?: RequestInit) {
    return app.request(input, init, env);
  },
};

let migrated = false;

/** Applies every PostgreSQL migration once per test file. */
export async function applyMigrations() {
  if (migrated) return;
  const directory = fileURLToPath(new URL("../migrations", import.meta.url));
  const files = readdirSync(directory)
    .filter((file) => file.endsWith(".sql"))
    .sort();
  for (const file of files) {
    await pglite.exec(readFileSync(`${directory}/${file}`, "utf8"));
  }
  migrated = true;
}
