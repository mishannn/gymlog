import { sql } from "drizzle-orm";
import {
  index,
  integer,
  primaryKey,
  real,
  sqliteTable,
  text,
  uniqueIndex,
} from "drizzle-orm/sqlite-core";

/** Milliseconds since epoch, matching the SPA's numeric timestamps. */
const ms = (name: string) => integer(name, { mode: "number" });

export const muscleGroups = sqliteTable("muscle_groups", {
  id: text("id").primaryKey(),
  labelRu: text("label_ru").notNull(),
  labelEn: text("label_en").notNull(),
  hintRu: text("hint_ru"),
  sortOrder: integer("sort_order").notNull().default(0),
  growthBase: integer("growth_base"),
  sizeWeight: real("size_weight"),
});

export const equipment = sqliteTable("equipment", {
  id: text("id").primaryKey(),
  labelRu: text("label_ru").notNull(),
  labelEn: text("label_en").notNull(),
  kind: text("kind").notNull(),
  sortOrder: integer("sort_order").notNull().default(0),
});

export const exerciseCategories = sqliteTable("exercise_categories", {
  id: text("id").primaryKey(),
  labelRu: text("label_ru").notNull(),
  labelEn: text("label_en").notNull(),
  sortOrder: integer("sort_order").notNull().default(0),
});

export const exerciseTargets = sqliteTable("exercise_targets", {
  id: text("id").primaryKey(),
  labelRu: text("label_ru").notNull(),
  labelEn: text("label_en").notNull(),
});

export const exercises = sqliteTable(
  "exercises",
  {
    id: text("id").primaryKey(),
    datasetId: text("dataset_id"),
    ownerId: text("owner_id"),
    nameEn: text("name_en").notNull(),
    nameRu: text("name_ru").notNull(),
    searchText: text("search_text").notNull(),
    primaryMuscleGroupId: text("primary_muscle_group_id")
      .notNull()
      .references(() => muscleGroups.id),
    equipmentId: text("equipment_id")
      .notNull()
      .references(() => equipment.id),
    categoryId: text("category_id")
      .notNull()
      .references(() => exerciseCategories.id),
    targetId: text("target_id").references(() => exerciseTargets.id),
    instructionsRu: text("instructions_ru"),
    mediaUrl: text("media_url"),
    attribution: text("attribution"),
    isCustom: integer("is_custom", { mode: "boolean" }).notNull().default(false),
    isActive: integer("is_active", { mode: "boolean" }).notNull().default(true),
    createdAt: ms("created_at").notNull(),
    updatedAt: ms("updated_at").notNull(),
  },
  (table) => [
    index("exercises_primary_group_idx").on(table.primaryMuscleGroupId),
    index("exercises_equipment_idx").on(table.equipmentId),
    index("exercises_category_idx").on(table.categoryId),
    index("exercises_owner_idx").on(table.ownerId),
    uniqueIndex("exercises_dataset_id_uidx").on(table.datasetId),
  ],
);

export const exerciseSecondaryMuscleGroups = sqliteTable(
  "exercise_secondary_muscle_groups",
  {
    exerciseId: text("exercise_id")
      .notNull()
      .references(() => exercises.id, { onDelete: "cascade" }),
    muscleGroupId: text("muscle_group_id")
      .notNull()
      .references(() => muscleGroups.id),
    position: integer("position").notNull().default(0),
  },
  (table) => [primaryKey({ columns: [table.exerciseId, table.muscleGroupId] })],
);

export const exerciseAliases = sqliteTable(
  "exercise_aliases",
  {
    id: text("id").primaryKey(),
    exerciseId: text("exercise_id")
      .notNull()
      .references(() => exercises.id, { onDelete: "cascade" }),
    alias: text("alias").notNull(),
    normalizedAlias: text("normalized_alias").notNull(),
    locale: text("locale").notNull(),
    userId: text("user_id"),
    source: text("source").notNull(),
  },
  (table) => [
    index("exercise_aliases_exercise_idx").on(table.exerciseId),
    index("exercise_aliases_normalized_idx").on(table.normalizedAlias),
    uniqueIndex("exercise_aliases_unique_idx").on(table.exerciseId, table.normalizedAlias, table.userId),
  ],
);

export const workouts = sqliteTable(
  "workouts",
  {
    id: text("id").primaryKey(),
    userId: text("user_id").notNull(),
    date: text("date").notNull(),
    startTime: text("start_time"),
    endTime: text("end_time"),
    note: text("note"),
    createdAt: ms("created_at").notNull(),
    updatedAt: ms("updated_at").notNull(),
    deletedAt: ms("deleted_at"),
    source: text("source").notNull().default("web"),
  },
  (table) => [
    index("workouts_user_date_idx").on(table.userId, table.date),
    index("workouts_user_updated_idx").on(table.userId, table.updatedAt),
  ],
);

export const workoutExercises = sqliteTable(
  "workout_exercises",
  {
    id: text("id").primaryKey(),
    workoutId: text("workout_id")
      .notNull()
      .references(() => workouts.id, { onDelete: "cascade" }),
    exerciseId: text("exercise_id")
      .notNull()
      .references(() => exercises.id),
    position: integer("position").notNull().default(0),
    createdAt: ms("created_at").notNull(),
    updatedAt: ms("updated_at").notNull(),
  },
  (table) => [
    index("workout_exercises_workout_idx").on(table.workoutId),
    index("workout_exercises_exercise_idx").on(table.exerciseId),
    uniqueIndex("workout_exercises_unique_idx").on(table.workoutId, table.exerciseId),
  ],
);

export const sets = sqliteTable(
  "sets",
  {
    id: text("id").primaryKey(),
    workoutId: text("workout_id")
      .notNull()
      .references(() => workouts.id, { onDelete: "cascade" }),
    exerciseId: text("exercise_id")
      .notNull()
      .references(() => exercises.id),
    position: integer("position").notNull().default(0),
    weightKg: real("weight_kg").notNull(),
    reps: integer("reps").notNull(),
    createdAt: ms("created_at").notNull(),
    updatedAt: ms("updated_at").notNull(),
    deletedAt: ms("deleted_at"),
  },
  (table) => [
    index("sets_workout_idx").on(table.workoutId),
    index("sets_exercise_idx").on(table.exerciseId),
    index("sets_workout_exercise_idx").on(table.workoutId, table.exerciseId),
  ],
);

export const userProfiles = sqliteTable("user_profiles", {
  userId: text("user_id").primaryKey(),
  timezone: text("timezone").notNull().default("Europe/Moscow"),
  units: text("units").notNull().default("metric"),
  experience: text("experience").notNull().default("intermediate"),
  mode: text("mode").notNull().default("growth"),
  daysPerWeek: integer("days_per_week").notNull().default(4),
  focusGroups: text("focus_groups").notNull().default(sql`'[]'`),
  createdAt: ms("created_at").notNull(),
  updatedAt: ms("updated_at").notNull(),
});

export const idempotencyKeys = sqliteTable(
  "idempotency_keys",
  {
    userId: text("user_id").notNull(),
    requestId: text("request_id").notNull(),
    tool: text("tool").notNull(),
    responseJson: text("response_json").notNull(),
    createdAt: ms("created_at").notNull(),
  },
  (table) => [primaryKey({ columns: [table.userId, table.requestId] })],
);

export const pendingActions = sqliteTable("pending_actions", {
  id: text("id").primaryKey(),
  userId: text("user_id").notNull(),
  action: text("action").notNull(),
  payloadJson: text("payload_json").notNull(),
  expiresAt: ms("expires_at").notNull(),
  consumedAt: ms("consumed_at"),
});

export const mcpAudit = sqliteTable(
  "mcp_audit",
  {
    id: text("id").primaryKey(),
    userId: text("user_id").notNull(),
    clientId: text("client_id"),
    tool: text("tool").notNull(),
    argsJson: text("args_json").notNull(),
    resultSummary: text("result_summary"),
    beforeJson: text("before_json"),
    afterJson: text("after_json"),
    createdAt: ms("created_at").notNull(),
  },
  (table) => [index("mcp_audit_user_created_idx").on(table.userId, table.createdAt)],
);

/**
 * Public registration is approval-first. Better Auth's `banned` flag blocks
 * session creation; this table is the admin-facing queue and the second,
 * server-side check in the session hook.
 */
export const userApproval = sqliteTable(
  "user_approval",
  {
    userId: text("user_id").primaryKey(),
    status: text("status", { enum: ["pending", "approved", "rejected"] })
      .notNull()
      .default("pending"),
    requestedAt: ms("requested_at").notNull(),
    reviewedAt: ms("reviewed_at"),
    reviewedBy: text("reviewed_by"),
    note: text("note"),
  },
  (table) => [index("user_approval_status_idx").on(table.status)],
);

/** Durable brute-force state shared by every isolate. */
export const rateLimits = sqliteTable(
  "rate_limits",
  {
    key: text("key").primaryKey(),
    attempts15: integer("attempts15").notNull().default(0),
    window15Start: ms("window15_start").notNull().default(0),
    attempts60: integer("attempts60").notNull().default(0),
    window60Start: ms("window60_start").notNull().default(0),
    attempts1440: integer("attempts1440").notNull().default(0),
    window1440Start: ms("window1440_start").notNull().default(0),
    blockedUntil: ms("blocked_until").notNull().default(0),
    updatedAt: ms("updated_at").notNull(),
  },
  (table) => [index("rate_limits_blocked_idx").on(table.blockedUntil)],
);

export const adminAudit = sqliteTable(
  "admin_audit",
  {
    id: text("id").primaryKey(),
    actorUserId: text("actor_user_id"),
    action: text("action").notNull(),
    targetType: text("target_type").notNull(),
    targetId: text("target_id"),
    detailJson: text("detail_json"),
    ipAddress: text("ip_address"),
    createdAt: ms("created_at").notNull(),
  },
  (table) => [
    index("admin_audit_created_idx").on(table.createdAt),
    index("admin_audit_target_idx").on(table.targetType, table.targetId),
  ],
);

export type ExerciseRow = typeof exercises.$inferSelect;
export type WorkoutRow = typeof workouts.$inferSelect;
export type SetRow = typeof sets.$inferSelect;
