import { neon } from "@neondatabase/serverless";
import { drizzle } from "drizzle-orm/neon-http";
import type { PgDatabase } from "drizzle-orm/pg-core";
import * as schema from "./schema";

/**
 * One database surface for the Worker (Neon HTTP) and the tests (PGlite).
 * Both drivers are Drizzle `PgDatabase` instances, so services only depend on
 * this type. Driver-specific behaviour is isolated in `createDb`/`runAtomic`.
 */
export type GymlogDb = PgDatabase<any, typeof schema>;

type BatchCapableDb = GymlogDb & {
  batch: (queries: readonly unknown[]) => Promise<unknown>;
};

const instances = new Map<string, GymlogDb>();

/**
 * Returns the Drizzle client for a Neon connection string, or the already
 * constructed client (PGlite in tests). HTTP connections are stateless, but
 * keeping one client per isolate URL avoids rebuilding the fetch wrapper.
 */
export function createDb(source: string | GymlogDb): GymlogDb {
  if (typeof source !== "string") return source;
  let db = instances.get(source);
  if (!db) {
    db = drizzle(neon(source), { schema });
    instances.set(source, db);
  }
  return db;
}

/**
 * Runs several queries atomically.
 *
 * Neon's HTTP driver supports `db.batch()` (one transaction), but it cannot run
 * an interactive transaction. PGlite has no `batch()` and uses a real
 * transaction instead. The callback receives the executor to build queries
 * against, so a query is never bound to the wrong session.
 */
export async function runAtomic(
  db: GymlogDb,
  build: (executor: GymlogDb) => readonly PromiseLike<unknown>[],
): Promise<void> {
  const batchCapable = db as Partial<BatchCapableDb>;
  if (typeof batchCapable.batch === "function") {
    const statements = build(db);
    if (statements.length) await batchCapable.batch(statements as never);
    return;
  }
  await db.transaction(async (tx) => {
    for (const statement of build(tx as unknown as GymlogDb)) {
      await statement;
    }
  });
}
