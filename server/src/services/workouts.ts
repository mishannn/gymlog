import { and, asc, count, desc, eq, gte, inArray, isNull, lte, sql } from "drizzle-orm";
import type { GymlogDb } from "../db";
import {
  exerciseCategories,
  exerciseSecondaryMuscleGroups,
  exercises,
  equipment,
  muscleGroups,
  sets,
  userProfiles,
  workoutExercises,
  workouts,
} from "../db/schema";
import { ToolError } from "../lib/errors";
import { chunk } from "../lib/chunk";
import { isDateKey, shiftDateKey, startOfWeekKey, todayKey, weekRange } from "../lib/time";
import type { ExerciseRef, WorkoutBundleOutput } from "../types";
import { loadExerciseRefs, loadSecondaryGroups, resolveExercise, toExerciseRef } from "./exercises";

export interface Profile {
  userId: string;
  timezone: string;
  units: string;
  experience: string;
  mode: string;
  daysPerWeek: number;
  focusGroups: string[];
  createdAt: number;
  updatedAt: number;
}

export async function getUserProfile(db: GymlogDb, userId: string): Promise<Profile> {
  const rows = await db.select().from(userProfiles).where(eq(userProfiles.userId, userId)).limit(1);
  const row = rows[0];
  if (row) {
    return {
      userId: row.userId,
      timezone: row.timezone,
      units: row.units,
      experience: row.experience,
      mode: row.mode,
      daysPerWeek: row.daysPerWeek,
      focusGroups: JSON.parse(row.focusGroups) as string[],
      createdAt: row.createdAt,
      updatedAt: row.updatedAt,
    };
  }
  const now = Date.now();
  const created = {
    userId,
    timezone: "Europe/Moscow",
    units: "metric",
    experience: "intermediate",
    mode: "growth",
    daysPerWeek: 4,
    focusGroups: "[]",
    createdAt: now,
    updatedAt: now,
  };
  await db.insert(userProfiles).values(created).onConflictDoNothing();
  return { ...created, focusGroups: [] };
}

export async function updateProfile(
  db: GymlogDb,
  userId: string,
  patch: {
    timezone?: string;
    units?: string;
    experience?: string;
    mode?: string;
    daysPerWeek?: number;
    focusGroups?: string[];
  },
) {
  const current = await getUserProfile(db, userId);
  const timezone = patch.timezone ?? current.timezone;
  if (timezone) {
    try {
      new Intl.DateTimeFormat("en-US", { timeZone: timezone });
    } catch {
      throw new ToolError("INVALID_INPUT", `Неизвестная таймзона: ${timezone}`);
    }
  }
  const experience = patch.experience ?? current.experience;
  if (!["beginner", "intermediate", "advanced"].includes(experience)) {
    throw new ToolError("INVALID_INPUT", "experience: beginner | intermediate | advanced");
  }
  const mode = patch.mode ?? current.mode;
  if (!["growth", "maintain"].includes(mode)) {
    throw new ToolError("INVALID_INPUT", "mode: growth | maintain");
  }
  const daysPerWeek = patch.daysPerWeek ?? current.daysPerWeek;
  if (!Number.isInteger(daysPerWeek) || daysPerWeek < 2 || daysPerWeek > 6) {
    throw new ToolError("INVALID_INPUT", "days_per_week: целое от 2 до 6");
  }
  const focus = patch.focusGroups ?? current.focusGroups;
  if (focus.length > 3) {
    throw new ToolError("INVALID_INPUT", "focus_groups: не больше 3 групп");
  }
  const known = await db.select({ id: muscleGroups.id }).from(muscleGroups);
  const knownIds = new Set(known.map((item) => item.id));
  for (const id of focus) {
    if (!knownIds.has(id)) throw new ToolError("INVALID_INPUT", `Неизвестная группа: ${id}`);
  }
  const now = Date.now();
  await db
    .update(userProfiles)
    .set({
      timezone,
      units: patch.units ?? current.units,
      experience,
      mode,
      daysPerWeek,
      focusGroups: JSON.stringify(focus),
      updatedAt: now,
    })
    .where(eq(userProfiles.userId, userId));
  return getUserProfile(db, userId);
}

type WorkoutRow = typeof workouts.$inferSelect;
type EntryRow = typeof workoutExercises.$inferSelect;
type SetRow = typeof sets.$inferSelect;

export async function assembleBundles(
  db: GymlogDb,
  userId: string,
  workoutRows: WorkoutRow[],
  opts?: { includeDeleted?: boolean },
): Promise<WorkoutBundleOutput[]> {
  if (!workoutRows.length) return [];
  const ids = workoutRows.map((row) => row.id);
  const entryRows: EntryRow[] = [];
  const setRows: SetRow[] = [];
  for (const part of chunk(ids, 50)) {
    const [entries, partSets] = await Promise.all([
      db
        .select()
        .from(workoutExercises)
        .where(inArray(workoutExercises.workoutId, part))
        .orderBy(asc(workoutExercises.position)),
      db
        .select()
        .from(sets)
        .where(
          opts?.includeDeleted
            ? inArray(sets.workoutId, part)
            : and(inArray(sets.workoutId, part), isNull(sets.deletedAt)),
        )
        .orderBy(asc(sets.position)),
    ]);
    entryRows.push(...entries);
    setRows.push(...partSets);
  }
  const exerciseIds = [
    ...new Set([...entryRows.map((row) => row.exerciseId), ...setRows.map((row) => row.exerciseId)]),
  ];
  const refs = await loadExerciseRefs(db, exerciseIds, userId);

  const entriesByWorkout = new Map<string, EntryRow[]>();
  for (const row of entryRows) {
    const list = entriesByWorkout.get(row.workoutId) ?? [];
    list.push(row);
    entriesByWorkout.set(row.workoutId, list);
  }
  const setsByWorkout = new Map<string, SetRow[]>();
  for (const row of setRows) {
    const list = setsByWorkout.get(row.workoutId) ?? [];
    list.push(row);
    setsByWorkout.set(row.workoutId, list);
  }

  return workoutRows.map((workout) => {
    const entries = entriesByWorkout.get(workout.id) ?? [];
    return {
      workout: {
        id: workout.id,
        date: workout.date,
        startTime: workout.startTime,
        endTime: workout.endTime,
        note: workout.note,
        createdAt: workout.createdAt,
        updatedAt: workout.updatedAt,
        deletedAt: workout.deletedAt,
        source: workout.source,
      },
      exercises: entries.map((entry) => {
        const ref: ExerciseRef =
          refs.get(entry.exerciseId) ?? {
            id: entry.exerciseId,
            name_ru: entry.exerciseId,
            name_en: entry.exerciseId,
            primary_muscle_group: { id: "unknown", label_ru: "Неизвестно" },
            secondary_muscle_groups: [],
            equipment: { id: "unknown", label_ru: "Неизвестно", kind: "other" },
            category: { id: "unknown", label_ru: "Неизвестно" },
            target: null,
          };
        const exerciseSets = (setsByWorkout.get(workout.id) ?? []).filter(
          (set) => set.exerciseId === entry.exerciseId,
        );
        return {
          id: entry.id,
          exerciseId: entry.exerciseId,
          position: entry.position,
          exercise: ref,
          volume: exerciseSets.reduce((sum, set) => sum + set.weightKg * set.reps, 0),
          sets: exerciseSets.map((set) => ({
            id: set.id,
            position: set.position,
            weight: set.weightKg,
            reps: set.reps,
            createdAt: set.createdAt,
            updatedAt: set.updatedAt,
            deletedAt: set.deletedAt,
          })),
        };
      }),
    };
  });
}

export async function getWorkout(
  db: GymlogDb,
  userId: string,
  query: { id?: string; date?: string },
) {
  const conditions = [eq(workouts.userId, userId), isNull(workouts.deletedAt)];
  if (query.id) conditions.push(eq(workouts.id, query.id));
  if (query.date) {
    if (!isDateKey(query.date)) throw new ToolError("INVALID_INPUT", "date: YYYY-MM-DD");
    conditions.push(eq(workouts.date, query.date));
  }
  const rows = await db
    .select()
    .from(workouts)
    .where(and(...conditions))
    .orderBy(desc(workouts.date), desc(workouts.startTime), desc(workouts.createdAt))
    .limit(1);
  const row = rows[0];
  if (!row) {
    throw new ToolError("WORKOUT_NOT_FOUND", "Тренировка не найдена", {
      hint: "Проверь дату или id; список есть в list_workouts.",
    });
  }
  const [bundle] = await assembleBundles(db, userId, [row]);
  return bundle!;
}

export async function listWorkouts(
  db: GymlogDb,
  userId: string,
  input: { from?: string; to?: string; limit?: number },
) {
  const limit = Math.min(Math.max(input.limit ?? 20, 1), 100);
  const conditions = [eq(workouts.userId, userId), isNull(workouts.deletedAt)];
  if (input.from) {
    if (!isDateKey(input.from)) throw new ToolError("INVALID_INPUT", "from: YYYY-MM-DD");
    conditions.push(gte(workouts.date, input.from));
  }
  if (input.to) {
    if (!isDateKey(input.to)) throw new ToolError("INVALID_INPUT", "to: YYYY-MM-DD");
    conditions.push(lte(workouts.date, input.to));
  }
  const rows = await db
    .select()
    .from(workouts)
    .where(and(...conditions))
    .orderBy(desc(workouts.date), desc(workouts.startTime), desc(workouts.createdAt))
    .limit(limit + 1);
  const hasMore = rows.length > limit;
  const bundles = await assembleBundles(db, userId, rows.slice(0, limit));
  return {
    ok: true as const,
    items: bundles.map((bundle) => ({
      id: bundle.workout.id,
      date: bundle.workout.date,
      start_time: bundle.workout.startTime,
      end_time: bundle.workout.endTime,
      note: bundle.workout.note,
      exercises: bundle.exercises.map((item) => item.exercise),
      set_count: bundle.exercises.reduce((sum, item) => sum + item.sets.length, 0),
      volume: bundle.exercises.reduce(
        (sum, item) => sum + item.sets.reduce((inner, set) => inner + set.weight * set.reps, 0),
        0,
      ),
    })),
    has_more: hasMore,
  };
}

export async function getExerciseHistory(
  db: GymlogDb,
  userId: string,
  exerciseInput: string,
  limit = 10,
) {
  const resolved = await resolveExercise(db, userId, exerciseInput);
  const exerciseId = resolved.row.id;
  const rows = await db
    .select({
      setId: sets.id,
      workoutId: sets.workoutId,
      date: workouts.date,
      startTime: workouts.startTime,
      weight: sets.weightKg,
      reps: sets.reps,
      position: sets.position,
    })
    .from(sets)
    .innerJoin(workouts, eq(sets.workoutId, workouts.id))
    .where(
      and(
        eq(workouts.userId, userId),
        isNull(workouts.deletedAt),
        eq(sets.exerciseId, exerciseId),
        isNull(sets.deletedAt),
      ),
    )
    .orderBy(desc(workouts.date), asc(sets.position));

  const byWorkout = new Map<string, typeof rows>();
  for (const row of rows) {
    const list = byWorkout.get(row.workoutId) ?? [];
    list.push(row);
    byWorkout.set(row.workoutId, list);
  }
  const sessions = [...byWorkout.entries()]
    .map(([workoutId, workoutSets]) => {
      const sorted = [...workoutSets].sort((a, b) => a.position - b.position);
      const top = [...sorted].sort((a, b) => b.weight - a.weight || b.reps - a.reps)[0]!;
      return {
        workout_id: workoutId,
        date: sorted[0]!.date,
        start_time: sorted[0]!.startTime,
        sets: sorted.map((set) => ({ id: setId(set.setId), weight: set.weight, reps: set.reps })),
        volume: sorted.reduce((sum, set) => sum + set.weight * set.reps, 0),
        top_set: { weight: top.weight, reps: top.reps },
      };
    })
    .sort((a, b) => b.date.localeCompare(a.date))
    .slice(0, Math.min(Math.max(limit, 1), 50));

  return {
    ok: true as const,
    exercise: resolved.ref,
    stats: {
      pr: rows.length ? Math.max(...rows.map((row) => row.weight)) : 0,
      pr_reps: rows.length ? Math.max(...rows.map((row) => row.reps)) : 0,
      e1rm: Math.round(
        (rows.reduce((best, row) => Math.max(best, row.weight * (1 + row.reps / 30)), 0) || 0) * 10,
      ) / 10,
      total_workouts: byWorkout.size,
      total_sets: rows.length,
      total_volume: rows.reduce((sum, row) => sum + row.weight * row.reps, 0),
    },
    sessions,
  };
}

function setId(value: string) {
  return value;
}

export async function getWeekSummary(
  db: GymlogDb,
  userId: string,
  input: { from?: string; to?: string },
) {
  const profile = await getUserProfile(db, userId);
  const range = weekRange(profile.timezone, input.from, input.to);
  const conditions = [
    eq(workouts.userId, userId),
    isNull(workouts.deletedAt),
    isNull(sets.deletedAt),
    gte(workouts.date, range.from),
    lte(workouts.date, range.to),
  ];
  const [totalRows, groupRows, equipmentRows] = await Promise.all([
    db
      .select({
        workouts: sql<number>`count(distinct ${workouts.id})`,
        sets: sql<number>`count(${sets.id})`,
        volume: sql<number>`coalesce(sum(${sets.weightKg} * ${sets.reps}), 0)`,
      })
      .from(workouts)
      .leftJoin(sets, eq(sets.workoutId, workouts.id))
      .where(and(...conditions)),
    db
      .select({
        id: muscleGroups.id,
        label_ru: muscleGroups.labelRu,
        sets: sql<number>`count(${sets.id})`,
        volume: sql<number>`coalesce(sum(${sets.weightKg} * ${sets.reps}), 0)`,
      })
      .from(sets)
      .innerJoin(workouts, eq(sets.workoutId, workouts.id))
      .innerJoin(exercises, eq(sets.exerciseId, exercises.id))
      .innerJoin(muscleGroups, eq(exercises.primaryMuscleGroupId, muscleGroups.id))
      .where(and(...conditions))
      .groupBy(muscleGroups.id, muscleGroups.labelRu, muscleGroups.sortOrder)
      .orderBy(asc(muscleGroups.sortOrder)),
    db
      .select({
        id: equipment.id,
        label_ru: equipment.labelRu,
        sets: sql<number>`count(${sets.id})`,
        volume: sql<number>`coalesce(sum(${sets.weightKg} * ${sets.reps}), 0)`,
      })
      .from(sets)
      .innerJoin(workouts, eq(sets.workoutId, workouts.id))
      .innerJoin(exercises, eq(sets.exerciseId, exercises.id))
      .innerJoin(equipment, eq(exercises.equipmentId, equipment.id))
      .where(and(...conditions))
      .groupBy(equipment.id, equipment.labelRu, equipment.sortOrder)
      .orderBy(asc(equipment.sortOrder)),
  ]);
  const totals = totalRows[0] ?? { workouts: 0, sets: 0, volume: 0 };
  return {
    ok: true as const,
    from: range.from,
    to: range.to,
    timezone: profile.timezone,
    workouts: Number(totals.workouts),
    sets: Number(totals.sets),
    volume: Number(totals.volume),
    by_muscle_group: groupRows.map((row) => ({
      id: row.id,
      label_ru: row.label_ru,
      sets: Number(row.sets),
      volume: Number(row.volume),
    })),
    by_equipment: equipmentRows.map((row) => ({
      id: row.id,
      label_ru: row.label_ru,
      sets: Number(row.sets),
      volume: Number(row.volume),
    })),
  };
}

async function weekTotals(db: GymlogDb, userId: string, from: string, to: string) {
  const rows = await db
    .select({
      workouts: sql<number>`count(distinct ${workouts.id})`,
      sets: sql<number>`count(${sets.id})`,
      volume: sql<number>`coalesce(sum(${sets.weightKg} * ${sets.reps}), 0)`,
    })
    .from(workouts)
    .leftJoin(sets, eq(sets.workoutId, workouts.id))
    .where(
      and(
        eq(workouts.userId, userId),
        isNull(workouts.deletedAt),
        isNull(sets.deletedAt),
        gte(workouts.date, from),
        lte(workouts.date, to),
      ),
    );
  const row = rows[0] ?? { workouts: 0, sets: 0, volume: 0 };
  return { workouts: Number(row.workouts), sets: Number(row.sets), volume: Number(row.volume) };
}

export async function getContext(db: GymlogDb, userId: string) {
  const profile = await getUserProfile(db, userId);
  const today = todayKey(profile.timezone);
  const weekStart = startOfWeekKey(today);
  const prevStart = shiftDateKey(weekStart, -7);
  const prevEnd = shiftDateKey(weekStart, -1);
  const [current, previous, latestRows] = await Promise.all([
    weekTotals(db, userId, weekStart, today),
    weekTotals(db, userId, prevStart, prevEnd),
    db
      .select()
      .from(workouts)
      .where(and(eq(workouts.userId, userId), isNull(workouts.deletedAt)))
      .orderBy(desc(workouts.date), desc(workouts.startTime), desc(workouts.createdAt))
      .limit(1),
  ]);
  const latest = latestRows.length ? (await assembleBundles(db, userId, latestRows))[0] : null;
  return {
    ok: true as const,
    profile: {
      timezone: profile.timezone,
      units: profile.units,
      experience: profile.experience,
      mode: profile.mode,
      days_per_week: profile.daysPerWeek,
      focus_groups: profile.focusGroups,
    },
    today,
    week: {
      from: weekStart,
      to: today,
      ...current,
      delta_volume: current.volume - previous.volume,
      delta_sets: current.sets - previous.sets,
      delta_workouts: current.workouts - previous.workouts,
    },
    last_workout: latest,
    usage_hint:
      "Для поиска упражнений сначала вызови get_exercise_facets; дата уже в таймзоне пользователя.",
  };
}

function validateWeight(weight: number) {
  if (!Number.isFinite(weight) || weight < 0 || weight > 500) {
    throw new ToolError("INVALID_INPUT", "Вес должен быть числом от 0 до 500 кг.");
  }
}

export function validateReps(reps: number) {
  if (!Number.isInteger(reps) || reps < 1 || reps > 100) {
    throw new ToolError("INVALID_INPUT", "Повторения должны быть целым числом от 1 до 100.");
  }
}

export function validateSet(set: { weight: number; reps: number }) {
  validateWeight(set.weight);
  validateReps(set.reps);
}

export async function logWorkout(
  db: GymlogDb,
  userId: string,
  input: {
    date?: string;
    exercises: Array<{ exercise: string; sets: Array<{ weight: number; reps: number }> }>;
    note?: string;
  },
) {
  const profile = await getUserProfile(db, userId);
  const date = input.date ?? todayKey(profile.timezone);
  if (!isDateKey(date)) throw new ToolError("INVALID_INPUT", "date: YYYY-MM-DD");
  if (!input.exercises.length) throw new ToolError("INVALID_INPUT", "Добавь хотя бы одно упражнение.");

  const merged = new Map<
    string,
    { exerciseId: string; ref: ExerciseRef; sets: Array<{ weight: number; reps: number }> }
  >();
  for (const item of input.exercises) {
    const exercise = await resolveExercise(db, userId, item.exercise);
    for (const set of item.sets) validateSet(set);
    const existing = merged.get(exercise.row.id);
    if (existing) existing.sets.push(...item.sets);
    else
      merged.set(exercise.row.id, {
        exerciseId: exercise.row.id,
        ref: exercise.ref,
        sets: [...item.sets],
      });
  }
  const resolved = [...merged.values()];

  const now = Date.now();
  const workoutId = crypto.randomUUID();
  const workoutRow = {
    id: workoutId,
    userId,
    date,
    startTime: null,
    endTime: null,
    note: input.note ?? null,
    createdAt: now,
    updatedAt: now,
    deletedAt: null,
    source: "mcp",
  } as const;
  await db.insert(workouts).values(workoutRow);

  const entryValues = resolved.map((item, index) => ({
    id: crypto.randomUUID(),
    workoutId,
    exerciseId: item.exerciseId,
    position: index + 1,
    createdAt: now,
    updatedAt: now,
  }));
  for (const part of chunk(entryValues, 15)) {
    await db.insert(workoutExercises).values(part);
  }

  const setValues = resolved.flatMap((item) =>
    item.sets.map((set, index) => ({
      id: crypto.randomUUID(),
      workoutId,
      exerciseId: item.exerciseId,
      position: index + 1,
      weightKg: set.weight,
      reps: set.reps,
      createdAt: now,
      updatedAt: now,
      deletedAt: null,
    })),
  );
  for (const part of chunk(setValues, 10)) {
    await db.insert(sets).values(part);
  }

  const [bundle] = await assembleBundles(db, userId, [{ ...workoutRow }]);
  return {
    ok: true as const,
    duplicate: false,
    workout: bundle!,
    resolved_date: date,
    exercises: resolved.map((item) => item.ref),
  };
}

export async function appendSets(
  db: GymlogDb,
  userId: string,
  input: {
    workoutId: string;
    exercise: string;
    sets: Array<{ weight: number; reps: number }>;
  },
) {
  const workoutRows = await db
    .select()
    .from(workouts)
    .where(and(eq(workouts.id, input.workoutId), eq(workouts.userId, userId), isNull(workouts.deletedAt)))
    .limit(1);
  const workout = workoutRows[0];
  if (!workout) throw new ToolError("WORKOUT_NOT_FOUND", "Тренировка не найдена.");
  const resolved = await resolveExercise(db, userId, input.exercise);
  if (!input.sets.length) throw new ToolError("INVALID_INPUT", "Нужен хотя бы один подход.");
  for (const set of input.sets) validateSet(set);

  const existingEntries = await db
    .select()
    .from(workoutExercises)
    .where(eq(workoutExercises.workoutId, workout.id));
  const entry = existingEntries.find((item) => item.exerciseId === resolved.row.id);
  const now = Date.now();
  if (!entry) {
    await db.insert(workoutExercises).values({
      id: crypto.randomUUID(),
      workoutId: workout.id,
      exerciseId: resolved.row.id,
      position: existingEntries.length + 1,
      createdAt: now,
      updatedAt: now,
    });
  }
  const existingSets = await db
    .select()
    .from(sets)
    .where(and(eq(sets.workoutId, workout.id), eq(sets.exerciseId, resolved.row.id), isNull(sets.deletedAt)));
  const start = existingSets.reduce((max, item) => Math.max(max, item.position), 0);
  const appendedSets = input.sets.map((set, index) => ({
    id: crypto.randomUUID(),
    workoutId: workout.id,
    exerciseId: resolved.row.id,
    position: start + index + 1,
    weightKg: set.weight,
    reps: set.reps,
    createdAt: now,
    updatedAt: now,
    deletedAt: null,
  }));
  for (const part of chunk(appendedSets, 10)) {
    await db.insert(sets).values(part);
  }
  await db.update(workouts).set({ updatedAt: now }).where(eq(workouts.id, workout.id));
  const [bundle] = await assembleBundles(db, userId, [{ ...workout, updatedAt: now }]);
  return { ok: true as const, duplicate: false, workout: bundle!, exercise: resolved.ref };
}

export async function findSetForUser(db: GymlogDb, userId: string, setId: string) {
  const rows = await db
    .select({ set: sets, workout: workouts })
    .from(sets)
    .innerJoin(workouts, eq(sets.workoutId, workouts.id))
    .where(
      and(
        eq(sets.id, setId),
        eq(workouts.userId, userId),
        isNull(workouts.deletedAt),
        isNull(sets.deletedAt),
      ),
    )
    .limit(1);
  return rows[0];
}

export async function updateSet(
  db: GymlogDb,
  userId: string,
  input: { setId: string; weight?: number; reps?: number },
) {
  const found = await findSetForUser(db, userId, input.setId);
  if (!found) throw new ToolError("SET_NOT_FOUND", "Подход не найден.");
  if (input.weight === undefined && input.reps === undefined) {
    throw new ToolError("INVALID_INPUT", "Укажи weight и/или reps.");
  }
  if (input.weight !== undefined) validateWeight(input.weight);
  if (input.reps !== undefined) validateReps(input.reps);
  const after = {
    ...found.set,
    weightKg: input.weight ?? found.set.weightKg,
    reps: input.reps ?? found.set.reps,
    updatedAt: Date.now(),
  };
  await db
    .update(sets)
    .set({ weightKg: after.weightKg, reps: after.reps, updatedAt: after.updatedAt })
    .where(eq(sets.id, after.id));
  await db.update(workouts).set({ updatedAt: after.updatedAt }).where(eq(workouts.id, found.workout.id));
  const refs = await loadExerciseRefs(db, [after.exerciseId], userId);
  return {
    ok: true as const,
    set: {
      id: after.id,
      workout_id: after.workoutId,
      weight: after.weightKg,
      reps: after.reps,
      position: after.position,
    },
    exercise: refs.get(after.exerciseId) ?? null,
    before: { weight: found.set.weightKg, reps: found.set.reps },
  };
}

export async function deleteSet(db: GymlogDb, userId: string, setId: string) {
  const found = await findSetForUser(db, userId, setId);
  if (!found) throw new ToolError("SET_NOT_FOUND", "Подход не найден.");
  const now = Date.now();
  await db.update(sets).set({ deletedAt: now, updatedAt: now }).where(eq(sets.id, setId));
  await db.update(workouts).set({ updatedAt: now }).where(eq(workouts.id, found.workout.id));
  const refs = await loadExerciseRefs(db, [found.set.exerciseId], userId);
  return {
    ok: true as const,
    deleted_set_id: setId,
    workout_id: found.workout.id,
    exercise: refs.get(found.set.exerciseId) ?? null,
    deleted_at: now,
  };
}

export async function softDeleteWorkout(db: GymlogDb, userId: string, workoutId: string) {
  const rows = await db
    .select()
    .from(workouts)
    .where(and(eq(workouts.id, workoutId), eq(workouts.userId, userId), isNull(workouts.deletedAt)))
    .limit(1);
  const workout = rows[0];
  if (!workout) throw new ToolError("WORKOUT_NOT_FOUND", "Тренировка не найдена.");
  const now = Date.now();
  await db.update(workouts).set({ deletedAt: now, updatedAt: now }).where(eq(workouts.id, workoutId));
  const bundle = (await assembleBundles(db, userId, [{ ...workout, deletedAt: now, updatedAt: now }]))[0]!;
  return { workout: bundle, deleted_at: now };
}

export async function workoutSnapshot(db: GymlogDb, userId: string, workoutId: string) {
  const rows = await db
    .select()
    .from(workouts)
    .where(and(eq(workouts.id, workoutId), eq(workouts.userId, userId)))
    .limit(1);
  if (!rows[0]) return null;
  return (await assembleBundles(db, userId, rows, { includeDeleted: true }))[0] ?? null;
}

export async function getLatestWorkout(db: GymlogDb, userId: string) {
  const rows = await db
    .select()
    .from(workouts)
    .where(and(eq(workouts.userId, userId), isNull(workouts.deletedAt)))
    .orderBy(desc(workouts.date), desc(workouts.startTime), desc(workouts.createdAt))
    .limit(1);
  if (!rows.length) return null;
  return (await assembleBundles(db, userId, rows))[0] ?? null;
}

export { loadSecondaryGroups, toExerciseRef, loadExerciseRefs };
export type { WorkoutRow };
