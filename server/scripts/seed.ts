/**
 * Seeds the full exercise catalog into Neon.
 *
 *   npm run seed
 *
 * Reads `DATABASE_URL_UNPOOLED` (preferred) or `DATABASE_URL` from
 * `server/.dev.vars` / the process environment. Apply migrations first:
 * `npm run db:migrate`. The seed is idempotent by dataset id: a second run
 * updates rows instead of duplicating them.
 */
import { config } from "dotenv";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { seedDataset } from "../src/catalog/seed";
import type { DatasetExercise } from "../src/catalog/reference";
import { createDb } from "../src/db";

config({ path: fileURLToPath(new URL("../.dev.vars", import.meta.url)) });
config();

const connectionString = process.env.DATABASE_URL_UNPOOLED ?? process.env.DATABASE_URL;
if (!connectionString) {
  throw new Error("Set DATABASE_URL_UNPOOLED or DATABASE_URL (see server/.dev.vars.example).");
}

const catalogPath = fileURLToPath(new URL("../../public/data/exercises.json", import.meta.url));
const dataset = JSON.parse(readFileSync(catalogPath, "utf8")) as DatasetExercise[];
if (!Array.isArray(dataset) || dataset.length < 1000) {
  throw new Error(`Unexpected catalog: ${catalogPath}`);
}

const db = createDb(connectionString);
const stats = await seedDataset(db, dataset);

console.log(
  `Seeded ${stats.exercises} exercises, ${stats.aliases} aliases, ${stats.secondary} secondary groups in ${stats.chunks} batches.`,
);
