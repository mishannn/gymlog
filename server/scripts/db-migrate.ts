/**
 * Runs `drizzle-kit migrate` after loading `server/.dev.vars` (if present).
 * CI has no `.dev.vars`; there the normal process environment is used.
 */
import { config } from "dotenv";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

config({ path: fileURLToPath(new URL("../.dev.vars", import.meta.url)) });
config();

const result = spawnSync("npx", ["--no-install", "drizzle-kit", "migrate"], {
  stdio: "inherit",
  env: process.env,
});
process.exit(result.status ?? 1);
