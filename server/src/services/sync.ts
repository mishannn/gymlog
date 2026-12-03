import { and, eq, inArray, isNull } from "drizzle-orm";
import type { GymlogDb } from "../db";
import {
  exerciseAliases,
  exerciseCategories,
  exerciseSecondaryMuscleGroups,
  exerciseTargets,
  exercises,
  equipment,
  muscleGroups,
  sets,
  workoutExercises,
  workouts,
} from "../db/schema";
import {
  buildSearchText,
  EQUIPMENT_ORDER,
  getAlias,
  normalizeText,
  resolveExerciseMuscleGroup,
  secondaryMuscleGroups as secondaryGroups,
} from "../catalog/reference";
import { ToolError } from "../lib/errors";
import { chunk } from "../lib/chunk";
import { isDateKey } from "../lib/time";
import type {
  CustomExerciseOutput,
  SyncPayload,
  SyncResponse,
  WorkoutBundleInput,
  WorkoutBundleOutput,
} from "../types";
import { assembleBundles, getUserProfile, validateSet } from "./workouts";
import { loadExerciseRows, loadSecondaryGroups, toExerciseRef } from "./exercises";

async function deterministicId(...parts: string[]) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(parts.join("\u0000")),
  );
  const bytes = new Uint8Array(digest).slice(0, 16);
  bytes[6] = ((bytes[6] ?? 0) & 0x0f) | 0x40;
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;
  const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function mergeNotes(server: string | null | undefined, client: string | null | undefined) {
  const left = (server ?? "").trim();
  const right = (client ?? "").trim();
  if (!left) return right || null;
  if (!right) return left;
  if (left === right) return left;
  if (left.includes(right)) return left;
  if (right.includes(left)) return right;
  return `${left}\n\n---\n\n${right}`;
}

function normalizeIncomingWorkout(input: WorkoutBundleInput): WorkoutBundleInput {
  if (!input?.workout?.id || typeof input.workout.id !== "string") {
    throw new ToolError("INVALID_INPUT", "The workout has no id.");
  }
  if (!isDateKey(input.workout.date)) {
    throw new ToolError("INVALID_INPUT", `Invalid workout date ${input.workout.id}: YYYY-MM-DD`);
  }
  const seenExercises = new Set<string>();
  const exercisesInput = (input.exercises ?? []).map((item) => {
    if (!item.exerciseId) throw new ToolError("INVALID_INPUT", "The exercise has no exerciseId.");
    if (seenExercises.has(item.exerciseId)) {
      throw new ToolError(
        "INVALID_INPUT",
        `Exercise ${item.exerciseId} appears twice in the workout; merge the sets.`,
      );
    }
    seenExercises.add(item.exerciseId);
    const seenSets = new Set<string>();
    const setsInput = (item.sets ?? []).map((set) => {
      if (!set.id || typeof set.id !== "string") {
        throw new ToolError("INVALID_INPUT", "The set has no id.");
      }
      if (seenSets.has(set.id)) {
        throw new ToolError("INVALID_INPUT", `Set ${set.id} appears twice.`);
      }
      seenSets.add(set.id);
      validateSet({ weight: set.weight, reps: set.reps });
      return set;
    });
    return { ...item, sets: setsInput };
  });
  return { workout: input.workout, exercises: exercisesInput };
}

interface ExerciseLookups {
  equipmentIds: Set<string>;
  categoryIds: Set<string>;
  targetIds: Set<string>;
  groupIds: Set<string>;
}

async function loadLookups(db: GymlogDb): Promise<ExerciseLookups> {
  const [equip, categories, targets, groups] = await Promise.all([
    db.select({ id: equipment.id }).from(equipment),
    db.select({ id: exerciseCategories.id }).from(exerciseCategories),
    db.select({ id: exerciseTargets.id }).from(exerciseTargets),
    db.select({ id: muscleGroups.id }).from(muscleGroups),
  ]);
  return {
    equipmentIds: new Set(equip.map((item) => item.id)),
    categoryIds: new Set(categories.map((item) => item.id)),
    targetIds: new Set(targets.map((item) => item.id)),
    groupIds: new Set(groups.map((item) => item.id)),
  };
}

function normalizeEquipment(value: string | undefined, lookups: ExerciseLookups) {
  if (value && lookups.equipmentIds.has(value)) return value;
  const normalized = normalizeText(value ?? "");
  const found = EQUIPMENT_ORDER.find((id) => normalizeText(id) === normalized);
  return found && lookups.equipmentIds.has(found) ? found : "body weight";
}

function chooseCategory(
  category: string | undefined,
  groupId: string,
  lookups: ExerciseLookups,
) {
  if (category && lookups.categoryIds.has(category)) return category;
  const group = muscleGroupsFallback.find((item) => item.id === groupId);
  if (group?.category && lookups.categoryIds.has(group.category)) return group.category;
  return lookups.categoryIds.has("waist") ? "waist" : [...lookups.categoryIds][0] ?? "waist";
}

const muscleGroupsFallback = [
  { id: "chest", category: "chest" },
  { id: "back", category: "back" },
  { id: "shoulders", category: "shoulders" },
  { id: "biceps", category: "upper arms" },
  { id: "triceps", category: "upper arms" },
  { id: "forearms", category: "lower arms" },
  { id: "core", category: "waist" },
  { id: "quads", category: "upper legs" },
  { id: "hamstrings", category: "upper legs" },
  { id: "glutes", category: "upper legs" },
  { id: "calves", category: "lower legs" },
];

async function insertExerciseExtras(
  db: GymlogDb,
  targetId: string,
  userId: string,
  aliasRu: string | undefined,
  nameRu: string | undefined,
  secondary: string[],
) {
  const aliasValues = [
    ...new Set([aliasRu, nameRu].filter((value): value is string => Boolean(value))),
  ].map((alias) => ({
    id: crypto.randomUUID(),
    exerciseId: targetId,
    alias,
    normalizedAlias: normalizeText(alias),
    locale: /[а-яё]/i.test(alias) ? "ru" : "en",
    userId,
    source: "user",
  }));
  if (aliasValues.length) {
    await db.insert(exerciseAliases).values(aliasValues).onConflictDoNothing();
  }
  if (secondary.length) {
    await db
      .insert(exerciseSecondaryMuscleGroups)
      .values(
        secondary.map((groupId, index) => ({
          exerciseId: targetId,
          muscleGroupId: groupId,
          position: index + 1,
        })),
      )
      .onConflictDoNothing();
  }
}

export async function mergeCustomExercises(
  db: GymlogDb,
  userId: string,
  incoming: NonNullable<SyncPayload["customExercises"]>,
) {
  const lookups = await loadLookups(db);
  const remap = new Map<string, string>();
  const now = Date.now();

  const ids = [...new Set(incoming.filter((item) => item?.id).map((item) => item.id))];
  const existingById = new Map<string, typeof exercises.$inferSelect>();
  for (const part of chunk(ids, 50)) {
    const rows = await db.select().from(exercises).where(inArray(exercises.id, part));
    for (const row of rows) existingById.set(row.id, row);
  }

  for (const item of incoming) {
    if (!item?.id || !item.name) continue;
    const existing = existingById.get(item.id);
    const existingName = existing ? normalizeText(existing.nameRu || existing.nameEn) : null;
    const incomingName = normalizeText(item.nameRu || item.name);
    const canReuse =
      !existing ||
      ((existing.ownerId === userId || existing.ownerId === null) &&
        (!existingName || existingName === incomingName));

    let targetId = item.id;
    if (existing && !canReuse) {
      targetId = await deterministicId("exercise", userId, item.id, incomingName);
      remap.set(item.id, targetId);
    }

    if (existing && canReuse && existing.ownerId !== userId) {
      // The id belongs to the global catalog; never overwrite it.
      targetId = await deterministicId("exercise", userId, item.id, incomingName);
      remap.set(item.id, targetId);
    }

    const raw = {
      name: item.name,
      name_ru: item.nameRu ?? item.name,
      category: item.category ?? "",
      equipment: item.equipment ?? "body weight",
      target: item.target ?? "",
      muscle_group: item.muscleGroup ?? "",
      secondary_muscles: item.secondaryMuscles ?? [],
    };
    const primary = lookups.groupIds.has(item.muscleGroup ?? "")
      ? (item.muscleGroup as string)
      : resolveExerciseMuscleGroup(raw);
    const secondary = secondaryGroups(raw, primary as never);
    const category = chooseCategory(item.category, primary, lookups);
    const equipmentId = normalizeEquipment(item.equipment, lookups);
    const targetIdValue = item.target && lookups.targetIds.has(item.target) ? item.target : null;
    const aliasRu = item.aliasRu?.trim() || getAlias(item.name);
    const nameRu = (item.nameRu || aliasRu || item.name).trim();
    const instructions = item.instructionStepsRu ?? [];
    const mediaUrl = item.mediaUrl ?? null;
    const isActive = item.isActive !== false;
    const updatedAt = item.updatedAt ?? now;

    const alreadyOwned = existing && existing.ownerId === userId && canReuse;
    if (alreadyOwned) {
      const incomingUpdatedAt = item.updatedAt ?? 0;
      if (incomingUpdatedAt <= (existing.updatedAt ?? 0)) continue;
      await db
        .update(exercises)
        .set({
          nameEn: item.name,
          nameRu,
          searchText: buildSearchText(item.name, nameRu, aliasRu),
          primaryMuscleGroupId: primary,
          equipmentId,
          categoryId: category,
          targetId: targetIdValue,
          instructionsRu: JSON.stringify(instructions),
          mediaUrl,
          attribution: item.attribution ?? null,
          isActive,
          updatedAt,
        })
        .where(eq(exercises.id, existing.id));
      await db
        .delete(exerciseSecondaryMuscleGroups)
        .where(eq(exerciseSecondaryMuscleGroups.exerciseId, existing.id));
      await insertExerciseExtras(db, existing.id, userId, aliasRu, item.nameRu, secondary);
      continue;
    }

    await db
      .insert(exercises)
      .values({
        id: targetId,
        datasetId: null,
        ownerId: userId,
        nameEn: item.name,
        nameRu,
        searchText: buildSearchText(item.name, nameRu, aliasRu),
        primaryMuscleGroupId: primary,
        equipmentId,
        categoryId: category,
        targetId: targetIdValue,
        instructionsRu: JSON.stringify(instructions),
        mediaUrl,
        attribution: item.attribution ?? null,
        isCustom: true,
        isActive,
        createdAt: item.createdAt ?? now,
        updatedAt,
      })
      .onConflictDoNothing();

    await insertExerciseExtras(db, targetId, userId, aliasRu, item.nameRu, secondary);
  }

  return remap;
}

async function applyWorkoutDeletions(
  db: GymlogDb,
  userId: string,
  ids: string[],
) {
  if (!ids.length) return;
  const now = Date.now();
  for (const part of chunk(ids, 50)) {
    // Soft delete, like MCP `delete_workout`: the row stays as the tombstone so
    // a stale device cannot recreate the workout. The ownership check runs in
    // syncAll before this point; a foreign id aborts the whole request.
    await db
      .update(workouts)
      .set({ deletedAt: now, updatedAt: now })
      .where(
        and(
          inArray(workouts.id, part),
          eq(workouts.userId, userId),
          isNull(workouts.deletedAt),
        ),
      );
  }
}

async function applySetDeletions(
  db: GymlogDb,
  ids: string[],
) {
  if (!ids.length) return;
  const now = Date.now();
  for (const part of chunk(ids, 50)) {
    // Ownership is validated in syncAll; the row stays as a soft-deleted
    // tombstone and a repeat request is a no-op.
    await db
      .update(sets)
      .set({ deletedAt: now, updatedAt: now })
      .where(
        and(
          inArray(sets.id, part),
          isNull(sets.deletedAt),
        ),
      );
  }
}

async function applyExerciseDeletions(
  db: GymlogDb,
  userId: string,
  ids: string[] | undefined,
) {
  if (!ids?.length) return;
  for (const part of chunk([...new Set(ids)], 50)) {
    const rows = await db
      .select()
      .from(exercises)
      .where(and(inArray(exercises.id, part), eq(exercises.ownerId, userId)));
    for (const row of rows) {
      // Soft hide, never a hard delete: workouts and sets may still reference
      // the row (on this or another device), and a dangling exercise id would
      // block those clients' next sync.
      if (!row.isActive) continue;
      await db
        .update(exercises)
        .set({ isActive: false, updatedAt: Date.now() })
        .where(eq(exercises.id, row.id));
    }
  }
}

export async function syncAll(
  db: GymlogDb,
  userId: string,
  payload: SyncPayload,
): Promise<SyncResponse> {
  await getUserProfile(db, userId);
  const incomingWorkouts = (payload.workouts ?? []).map(normalizeIncomingWorkout);
  const seenWorkoutIds = new Set<string>();
  for (const bundle of incomingWorkouts) {
    if (seenWorkoutIds.has(bundle.workout.id)) {
      throw new ToolError(
        "INVALID_INPUT",
        `Workout ${bundle.workout.id} appears twice in the request; send it as a single bundle.`,
      );
    }
    seenWorkoutIds.add(bundle.workout.id);
  }

  // Refuse foreign ids before writing anything: a client must not be able to
  // append exercises/sets to another user's workout (the insert would silently
  // hit the primary key and the child rows would still be written).
  const workoutIds = incomingWorkouts.map((bundle) => bundle.workout.id);
  const existingRows: Array<typeof workouts.$inferSelect> = [];
  for (const part of chunk(workoutIds, 50)) {
    existingRows.push(
      ...(await db.select().from(workouts).where(inArray(workouts.id, part))),
    );
  }
  const foreign = existingRows.filter((row) => row.userId !== userId);
  if (foreign.length) {
    throw new ToolError(
      "WORKOUT_ID_CONFLICT",
      `Workout ${foreign[0]?.id ?? ""} already belongs to another user.`,
      { hint: "Importing another user's workout is not allowed. Change the id or clear local data." },
    );
  }
  const deletedWorkoutIds = [...new Set(payload.deletedWorkoutIds ?? [])];
  const deletionRows: Array<{ id: string; userId: string }> = [];
  for (const part of chunk(deletedWorkoutIds, 50)) {
    deletionRows.push(
      ...(await db
        .select({ id: workouts.id, userId: workouts.userId })
        .from(workouts)
        .where(inArray(workouts.id, part))),
    );
  }
  const foreignDeletion = deletionRows.filter((row) => row.userId !== userId);
  if (foreignDeletion.length) {
    throw new ToolError(
      "WORKOUT_ID_CONFLICT",
      `Workout ${foreignDeletion[0]?.id ?? ""} already belongs to another user.`,
      { hint: "Deleting another user's workouts is not allowed." },
    );
  }
  const deletedSetIds = [...new Set(payload.deletedSetIds ?? [])];
  const setDeletionRows: Array<{ id: string; workoutUserId: string }> = [];
  for (const part of chunk(deletedSetIds, 50)) {
    setDeletionRows.push(
      ...(await db
        .select({ id: sets.id, workoutUserId: workouts.userId })
        .from(sets)
        .innerJoin(workouts, eq(sets.workoutId, workouts.id))
        .where(inArray(sets.id, part))),
    );
  }
  const foreignSetDeletion = setDeletionRows.filter((row) => row.workoutUserId !== userId);
  if (foreignSetDeletion.length) {
    throw new ToolError(
      "SET_ID_CONFLICT",
      `Set ${foreignSetDeletion[0]?.id ?? ""} belongs to another user's workout.`,
      { hint: "Deleting another user's sets is not allowed." },
    );
  }
  // Both ownership checks passed: only now touch the rows, so a foreign id
  // rejects the whole request without a partial delete.
  await applyWorkoutDeletions(db, userId, deletedWorkoutIds);
  await applySetDeletions(db, deletedSetIds);
  const deletedSetIdSet = new Set(deletedSetIds);

  // Deletion wins if the same id also arrived in the stale workout bundle.
  // A previously soft-deleted workout must not accept new rows from a device
  // that has not seen the deletion yet.
  const deletedWorkoutIdSet = new Set(deletedWorkoutIds);
  const alreadyDeleted = new Set(
    existingRows.filter((row) => row.deletedAt !== null).map((row) => row.id),
  );
  const activeIncomingWorkouts = incomingWorkouts.filter(
    (bundle) =>
      !deletedWorkoutIdSet.has(bundle.workout.id) && !alreadyDeleted.has(bundle.workout.id),
  );

  const remap = await mergeCustomExercises(db, userId, payload.customExercises ?? []);
  const existingById = new Map(existingRows.map((row) => [row.id, row]));

  const allExerciseIds = new Set<string>();
  for (const bundle of activeIncomingWorkouts) {
    for (const item of bundle.exercises) {
      allExerciseIds.add(remap.get(item.exerciseId) ?? item.exerciseId);
    }
  }
  const knownIds = new Set<string>();
  for (const part of chunk([...allExerciseIds], 50)) {
    const known = await db
      .select({ id: exercises.id })
      .from(exercises)
      .where(inArray(exercises.id, part));
    for (const item of known) knownIds.add(item.id);
  }
  const missing = [...allExerciseIds].filter((id) => !knownIds.has(id));
  if (missing.length) {
    throw new ToolError(
      "INVALID_INPUT",
      `Unknown exercises: ${missing.slice(0, 10).join(", ")}. Pass them in customExercises.`,
    );
  }


  const incomingSetIds = [
    ...new Set(
      activeIncomingWorkouts.flatMap((bundle) =>
        bundle.exercises.flatMap((item) => item.sets.map((set) => set.id)),
      ),
    ),
  ];
  const existingSetRows: Array<{ set: typeof sets.$inferSelect; workoutUserId: string }> = [];
  for (const part of chunk(incomingSetIds, 50)) {
    existingSetRows.push(
      ...(await db
        .select({ set: sets, workoutUserId: workouts.userId })
        .from(sets)
        .innerJoin(workouts, eq(sets.workoutId, workouts.id))
        .where(inArray(sets.id, part))),
    );
  }
  const existingSetById = new Map(existingSetRows.map((row) => [row.set.id, row.set]));
  const setOwnerById = new Map(existingSetRows.map((row) => [row.set.id, row.workoutUserId]));

  const incomingEntryIds = [
    ...new Set(
      activeIncomingWorkouts.flatMap((bundle) =>
        bundle.exercises
          .map((item) => item.id)
          .filter((id): id is string => typeof id === "string" && id.length > 0),
      ),
    ),
  ];
  const knownEntryIds = new Set<string>();
  for (const part of chunk(incomingEntryIds, 50)) {
    const rows = await db
      .select({ id: workoutExercises.id })
      .from(workoutExercises)
      .where(inArray(workoutExercises.id, part));
    for (const row of rows) knownEntryIds.add(row.id);
  }

  const now = Date.now();

  for (const bundle of activeIncomingWorkouts) {
    const incoming = bundle.workout;
    const existing = existingById.get(incoming.id);
    let workoutId = incoming.id;
    let workoutUpdatedAt = now;

    if (!existing) {
      const workoutRow = {
        id: incoming.id,
        userId,
        date: incoming.date,
        startTime: incoming.startTime ?? null,
        endTime: incoming.endTime ?? null,
        note: mergeNotes(null, incoming.note),
        createdAt: incoming.createdAt ?? now,
        updatedAt: incoming.updatedAt ?? now,
        deletedAt: null,
        source: "web",
      };
      await db.insert(workouts).values(workoutRow).onConflictDoNothing();
    } else {
      // Notes are merged (never lost), scalar fields follow the newest edit so
      // a deliberate date/time change is not reverted by the next pull.
      const incomingIsNewer =
        incoming.updatedAt === undefined || incoming.updatedAt > (existing.updatedAt ?? 0);
      const date = incomingIsNewer ? incoming.date : existing.date;
      const startTime = incomingIsNewer ? (incoming.startTime ?? null) : existing.startTime;
      const endTime = incomingIsNewer ? (incoming.endTime ?? null) : existing.endTime;
      const note = mergeNotes(existing.note, incoming.note);
      const changed =
        note !== existing.note ||
        date !== existing.date ||
        startTime !== existing.startTime ||
        endTime !== existing.endTime;
      if (changed) {
        workoutUpdatedAt = now;
        await db
          .update(workouts)
          .set({
            date,
            note,
            startTime,
            endTime,
            updatedAt: workoutUpdatedAt,
          })
          .where(eq(workouts.id, existing.id));
      }
    }

    const existingEntries = await db
      .select()
      .from(workoutExercises)
      .where(eq(workoutExercises.workoutId, workoutId));
    const entryByExercise = new Map(existingEntries.map((entry) => [entry.exerciseId, entry]));
    let nextEntryPosition = existingEntries.reduce((max, item) => Math.max(max, item.position), 0);
    const newEntries: Array<typeof workoutExercises.$inferInsert> = [];

    for (const item of bundle.exercises) {
      const exerciseId = remap.get(item.exerciseId) ?? item.exerciseId;
      if (!entryByExercise.has(exerciseId)) {
        nextEntryPosition += 1;
        const entryId =
          item.id && !knownEntryIds.has(item.id) ? item.id : crypto.randomUUID();
        knownEntryIds.add(entryId);
        const entry = {
          id: entryId,
          workoutId,
          exerciseId,
          position: item.position ?? nextEntryPosition,
          createdAt: now,
          updatedAt: now,
        };
        newEntries.push(entry);
        entryByExercise.set(exerciseId, entry as typeof workoutExercises.$inferSelect);
      }
    }
    for (const part of chunk(newEntries, 15)) {
      await db.insert(workoutExercises).values(part);
    }

    const allSetsForWorkout = await db.select().from(sets).where(eq(sets.workoutId, workoutId));
    const setByWorkoutPosition = new Map<string, (typeof sets.$inferSelect)[]>();
    for (const set of allSetsForWorkout) {
      const list = setByWorkoutPosition.get(set.exerciseId) ?? [];
      list.push(set);
      setByWorkoutPosition.set(set.exerciseId, list);
    }

    const newSets: Array<typeof sets.$inferInsert> = [];

    for (const item of bundle.exercises) {
      const exerciseId = remap.get(item.exerciseId) ?? item.exerciseId;
      const exerciseSets = [...(setByWorkoutPosition.get(exerciseId) ?? [])];
      let nextPosition = exerciseSets.reduce((max, set) => Math.max(max, set.position), 0);

      for (const set of item.sets) {
        // A stale device may still send a set deleted on another device.
        if (deletedSetIdSet.has(set.id)) continue;
        const existingSet = existingSetById.get(set.id);
        if (existingSet?.deletedAt) {
          // A soft-deleted server set stays deleted; the client sees the tombstone.
          continue;
        }
        if (
          existingSet &&
          setOwnerById.get(set.id) === userId &&
          existingSet.workoutId === workoutId &&
          existingSet.exerciseId === exerciseId
        ) {
          const samePosition = set.position === undefined || set.position === existingSet.position;
          if (
            existingSet.weightKg === set.weight &&
            existingSet.reps === set.reps &&
            samePosition
          ) {
            continue;
          }
          // Same set id on the same exercise is an edit, not a new set: apply
          // it last-writer-wins instead of growing a duplicate every time.
          const canApply = set.updatedAt === undefined || set.updatedAt >= (existingSet.updatedAt ?? 0);
          if (canApply) {
            await db
              .update(sets)
              .set({
                position: set.position ?? existingSet.position,
                weightKg: set.weight,
                reps: set.reps,
                updatedAt: set.updatedAt ?? now,
              })
              .where(eq(sets.id, existingSet.id));
          }
          continue;
        }
        if (existingSet) {
          // Id collision with another workout (or another user): preserve data.
          nextPosition += 1;
          newSets.push({
            id: await deterministicId(
              "set",
              userId,
              workoutId,
              set.id,
              String(set.weight),
              String(set.reps),
            ),
            workoutId,
            exerciseId,
            position: nextPosition,
            weightKg: set.weight,
            reps: set.reps,
            createdAt: set.createdAt ?? now,
            updatedAt: set.updatedAt ?? now,
            deletedAt: null,
          });
          continue;
        }
        nextPosition += 1;
        newSets.push({
          id: set.id,
          workoutId,
          exerciseId,
          position: set.position ?? nextPosition,
          weightKg: set.weight,
          reps: set.reps,
          createdAt: set.createdAt ?? now,
          updatedAt: set.updatedAt ?? now,
          deletedAt: null,
        });
      }
    }
    for (const part of chunk(newSets, 10)) {
      await db.insert(sets).values(part).onConflictDoNothing();
    }
  }

  await applyExerciseDeletions(db, userId, payload.deletedExerciseIds);

  return getFullSyncState(db, userId);
}

export async function getFullSyncState(db: GymlogDb, userId: string): Promise<SyncResponse> {
  const [workoutRows, customRows] = await Promise.all([
    db
      .select()
      .from(workouts)
      .where(eq(workouts.userId, userId))
      .orderBy(workouts.date, workouts.createdAt),
    db
      .select()
      .from(exercises)
      .where(and(eq(exercises.ownerId, userId), eq(exercises.isCustom, true)))
      .orderBy(exercises.createdAt),
  ]);
  const bundles: WorkoutBundleOutput[] = await assembleBundles(db, userId, workoutRows, {
    includeDeleted: true,
  });
  const customIds = customRows.map((row) => row.id);
  const secondary = await loadSecondaryGroups(db, customIds);
  const customRefs = await loadExerciseRows(db, customIds, userId);
  const customExercises: CustomExerciseOutput[] = customRows.map((row) => {
    const refRow = customRefs.get(row.id);
    const ref = refRow ? toExerciseRef(refRow, secondary.get(row.id) ?? []) : null;
    return {
      id: row.id,
      datasetId: row.datasetId ?? undefined,
      source: "custom",
      name: row.nameEn,
      nameRu: row.nameRu,
      aliasRu: undefined,
      category: row.categoryId,
      equipment: row.equipmentId,
      target: row.targetId ?? "",
      muscleGroup: row.primaryMuscleGroupId,
      secondaryMuscles: (secondary.get(row.id) ?? []).map((group) => group.id),
      instructionStepsRu: row.instructionsRu ? (JSON.parse(row.instructionsRu) as string[]) : [],
      mediaUrl: row.mediaUrl ?? undefined,
      attribution: row.attribution ?? undefined,
      isActive: row.isActive,
      searchText: row.searchText,
      createdAt: row.createdAt,
      updatedAt: row.updatedAt,
      exerciseRef:
        ref ?? {
          id: row.id,
          name_ru: row.nameRu,
          name_en: row.nameEn,
          primary_muscle_group: { id: row.primaryMuscleGroupId, label_ru: row.primaryMuscleGroupId },
          secondary_muscle_groups: [],
          equipment: { id: row.equipmentId, label_ru: row.equipmentId, kind: "other" },
          category: { id: row.categoryId, label_ru: row.categoryId },
          target: row.targetId ? { id: row.targetId, label_ru: row.targetId } : null,
        },
    };
  });
  return { workouts: bundles, customExercises, syncedAt: Date.now() };
}

export async function getSyncState(db: GymlogDb, userId: string) {
  return getFullSyncState(db, userId);
}
