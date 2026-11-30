import { drizzle, type DrizzleD1Database } from "drizzle-orm/d1";
import * as schema from "./schema";

export type GymlogDb = DrizzleD1Database<typeof schema>;

export function createDb(d1: D1Database): GymlogDb {
  return drizzle(d1, { schema });
}
