import { and, desc, eq, ne } from "drizzle-orm";
import type { GymlogDb } from "../db";
import {
  exerciseAliases,
  exerciseSecondaryMuscleGroups,
  exercises,
  mcpAudit,
  sets,
  userProfiles,
  workoutExercises,
  workouts,
} from "../db/schema";
import { ToolError } from "../lib/errors";
import { chunk } from "../lib/chunk";
import type { WorkoutBundleOutput } from "../types";
import type { Profile } from "./workouts";

export type AuditSnapshot =
  | { kind: "workout"; workout: WorkoutBundleOutput }
  | {
      kind: "set";
      set: {
        id: string;
        workoutId: string;
        exerciseId: string;
        position: number;
        weight: number;
        reps: number;
        createdAt: number;
        updatedAt: number;
        deletedAt: number | null;
      };
    }
  | { kind: "exercise"; exerciseId: string }
  | { kind: "profile"; profile: Profile };

export interface AuditInput {
  userId: string;
  clientId?: string | null;
  tool: string;
  args: unknown;
  resultSummary?: string;
  before?: AuditSnapshot | null;
  after?: AuditSnapshot | null;
}

export async function recordAudit(db: GymlogDb, input: AuditInput) {
  await db.insert(mcpAudit).values({
    id: crypto.randomUUID(),
    userId: input.userId,
    clientId: input.clientId ?? null,
    tool: input.tool,
    argsJson: JSON.stringify(input.args ?? {}),
    resultSummary: input.resultSummary ?? null,
    beforeJson: input.before ? JSON.stringify(input.before) : null,
    afterJson: input.after ? JSON.stringify(input.after) : null,
    createdAt: Date.now(),
  });
}

export async function setSnapshot(
  db: GymlogDb,
  userId: string,
  setId: string,
): Promise<AuditSnapshot | null> {
  const rows = await db
    .select({ set: sets })
    .from(sets)
    .innerJoin(workouts, eq(sets.workoutId, workouts.id))
    .where(and(eq(sets.id, setId), eq(workouts.userId, userId)))
    .limit(1);
  const row = rows[0];
  if (!row) return null;
  return {
    kind: "set",
    set: {
      id: row.set.id,
      workoutId: row.set.workoutId,
      exerciseId: row.set.exerciseId,
      position: row.set.position,
      weight: row.set.weightKg,
      reps: row.set.reps,
      createdAt: row.set.createdAt,
      updatedAt: row.set.updatedAt,
      deletedAt: row.set.deletedAt,
    },
  };
}

export async function profileSnapshot(
  db: GymlogDb,
  userId: string,
): Promise<AuditSnapshot | null> {
  const rows = await db.select().from(userProfiles).where(eq(userProfiles.userId, userId)).limit(1);
  const row = rows[0];
  if (!row) return null;
  return {
    kind: "profile",
    profile: {
      userId: row.userId,
      timezone: row.timezone,
      units: row.units,
      experience: row.experience,
      mode: row.mode,
      daysPerWeek: row.daysPerWeek,
      focusGroups: JSON.parse(row.focusGroups) as string[],
      createdAt: row.createdAt,
      updatedAt: row.updatedAt,
    },
  };
}

async function restoreWorkout(db: GymlogDb, userId: string, snapshot: WorkoutBundleOutput) {
  const workoutId = snapshot.workout.id;
  const owner = await db
    .select({ id: workouts.id })
    .from(workouts)
    .where(and(eq(workouts.id, workoutId), eq(workouts.userId, userId)))
    .limit(1);
  if (!owner.length) {
    throw new ToolError("WORKOUT_NOT_FOUND", "Нельзя откатить: тренировка не найдена.");
  }
  await db.delete(sets).where(eq(sets.workoutId, workoutId));
  await db.delete(workoutExercises).where(eq(workoutExercises.workoutId, workoutId));
  await db
    .update(workouts)
    .set({
      date: snapshot.workout.date,
      startTime: snapshot.workout.startTime,
      endTime: snapshot.workout.endTime,
      note: snapshot.workout.note,
      createdAt: snapshot.workout.createdAt,
      updatedAt: snapshot.workout.updatedAt,
      deletedAt: snapshot.workout.deletedAt,
      source: snapshot.workout.source,
    })
    .where(eq(workouts.id, workoutId));

  const entryValues = snapshot.exercises.map((item) => ({
    id: crypto.randomUUID(),
    workoutId,
    exerciseId: item.exerciseId,
    position: item.position,
    createdAt: snapshot.workout.createdAt,
    updatedAt: snapshot.workout.updatedAt,
  }));
  for (const part of chunk(entryValues, 15)) {
    await db.insert(workoutExercises).values(part);
  }
  const setValues = snapshot.exercises.flatMap((item) =>
    item.sets.map((set) => ({
      id: set.id,
      workoutId,
      exerciseId: item.exerciseId,
      position: set.position,
      weightKg: set.weight,
      reps: set.reps,
      createdAt: set.createdAt,
      updatedAt: set.updatedAt,
      deletedAt: set.deletedAt,
    })),
  );
  for (const part of chunk(setValues, 10)) {
    await db.insert(sets).values(part);
  }
}

async function hardDeleteWorkout(db: GymlogDb, userId: string, workoutId: string) {
  const owner = await db
    .select({ id: workouts.id })
    .from(workouts)
    .where(and(eq(workouts.id, workoutId), eq(workouts.userId, userId)))
    .limit(1);
  if (!owner.length) return;
  await db.delete(sets).where(eq(sets.workoutId, workoutId));
  await db.delete(workoutExercises).where(eq(workoutExercises.workoutId, workoutId));
  await db.delete(workouts).where(eq(workouts.id, workoutId));
}

async function restoreSet(
  db: GymlogDb,
  snapshot: Extract<AuditSnapshot, { kind: "set" }>["set"],
) {
  const existing = await db.select().from(sets).where(eq(sets.id, snapshot.id)).limit(1);
  if (existing[0]) {
    await db
      .update(sets)
      .set({
        workoutId: snapshot.workoutId,
        exerciseId: snapshot.exerciseId,
        position: snapshot.position,
        weightKg: snapshot.weight,
        reps: snapshot.reps,
        createdAt: snapshot.createdAt,
        updatedAt: snapshot.updatedAt,
        deletedAt: snapshot.deletedAt,
      })
      .where(eq(sets.id, snapshot.id));
  } else {
    await db.insert(sets).values({
      id: snapshot.id,
      workoutId: snapshot.workoutId,
      exerciseId: snapshot.exerciseId,
      position: snapshot.position,
      weightKg: snapshot.weight,
      reps: snapshot.reps,
      createdAt: snapshot.createdAt,
      updatedAt: snapshot.updatedAt,
      deletedAt: snapshot.deletedAt,
    });
  }
}

export async function undoLastChange(db: GymlogDb, userId: string) {
  const rows = await db
    .select()
    .from(mcpAudit)
    .where(and(eq(mcpAudit.userId, userId), ne(mcpAudit.tool, "undo_last_change")))
    .orderBy(desc(mcpAudit.createdAt))
    .limit(1);
  const row = rows[0];
  if (!row) throw new ToolError("NOT_FOUND", "Нет изменений MCP, которые можно откатить.");

  const before = row.beforeJson ? (JSON.parse(row.beforeJson) as AuditSnapshot) : null;
  const after = row.afterJson ? (JSON.parse(row.afterJson) as AuditSnapshot) : null;
  const target = after ?? before;
  if (!target) throw new ToolError("NOT_FOUND", "У последнего изменения нет снимка для отката.");

  if (target.kind === "workout") {
    if (!before) {
      await hardDeleteWorkout(db, userId, target.workout.workout.id);
    } else if (before.kind === "workout") {
      await restoreWorkout(db, userId, before.workout);
    }
  } else if (target.kind === "set") {
    if (!before) {
      await db.delete(sets).where(eq(sets.id, target.set.id));
    } else if (before.kind === "set") {
      await restoreSet(db, before.set);
    }
  } else if (target.kind === "exercise") {
    const used = await db
      .select({ id: sets.id })
      .from(sets)
      .where(eq(sets.exerciseId, target.exerciseId))
      .limit(1);
    if (used.length) {
      await db
        .update(exercises)
        .set({ isActive: false, updatedAt: Date.now() })
        .where(and(eq(exercises.id, target.exerciseId), eq(exercises.ownerId, userId)));
    } else {
      await db.delete(exerciseAliases).where(eq(exerciseAliases.exerciseId, target.exerciseId));
      await db
        .delete(exerciseSecondaryMuscleGroups)
        .where(eq(exerciseSecondaryMuscleGroups.exerciseId, target.exerciseId));
      await db
        .delete(exercises)
        .where(and(eq(exercises.id, target.exerciseId), eq(exercises.ownerId, userId)));
    }
  } else if (target.kind === "profile" && before?.kind === "profile") {
    await db
      .update(userProfiles)
      .set({
        timezone: before.profile.timezone,
        units: before.profile.units,
        experience: before.profile.experience,
        mode: before.profile.mode,
        daysPerWeek: before.profile.daysPerWeek,
        focusGroups: JSON.stringify(before.profile.focusGroups),
        createdAt: before.profile.createdAt,
        updatedAt: before.profile.updatedAt,
      })
      .where(eq(userProfiles.userId, userId));
  }

  // Mark the audit entry as undone so a second call moves further back.
  await db
    .update(mcpAudit)
    .set({ resultSummary: "undone" })
    .where(eq(mcpAudit.id, row.id));

  return {
    ok: true as const,
    undone_tool: row.tool,
    undone_at: row.createdAt,
    kind: target.kind,
  };
}
