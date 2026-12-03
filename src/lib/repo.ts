import { db } from './db';
import { buildSearchText } from './aliases';
import type { Exercise, Workout, WorkoutExercise, WorkoutSet } from './types';
import { todayKey } from './utils';
import { recordLocalDeletes } from './sync/engine';

export async function createWorkout(date = todayKey()): Promise<string> {
  const now = Date.now();
  const workout: Workout = {
    id: crypto.randomUUID(),
    date,
    createdAt: now,
    updatedAt: now,
  };
  await db.workouts.add(workout);
  return workout.id;
}

export async function createWorkoutWithExercise(
  exerciseId: string,
  date = todayKey(),
): Promise<string> {
  const workoutId = await createWorkout(date);
  await addExerciseToWorkout(workoutId, exerciseId);
  return workoutId;
}

export async function updateWorkoutSchedule(
  workoutId: string,
  schedule: Pick<Workout, 'date' | 'startTime' | 'endTime'>,
) {
  await db.workouts.update(workoutId, {
    date: schedule.date,
    startTime: schedule.startTime || undefined,
    endTime: schedule.endTime || undefined,
    updatedAt: Date.now(),
  });
}

export async function addExerciseToWorkout(workoutId: string, exerciseId: string) {
  const entries = await db.workoutExercises.where('workoutId').equals(workoutId).toArray();
  const existing = entries.find((entry) => entry.exerciseId === exerciseId);
  if (existing) return existing.id;

  const now = Date.now();
  const position = entries.reduce((max, entry) => Math.max(max, entry.position), 0) + 1;
  const entry: WorkoutExercise = {
    id: crypto.randomUUID(),
    workoutId,
    exerciseId,
    position,
    createdAt: now,
    updatedAt: now,
  };
  await db.workoutExercises.add(entry);
  return entry.id;
}

export async function logSet(workoutId: string, exerciseId: string, weight: number, reps: number) {
  const previous = await db.sets
    .where('[workoutId+exerciseId]')
    .equals([workoutId, exerciseId])
    .toArray();
  const now = Date.now();
  const position = previous.reduce((max, set) => Math.max(max, set.position), 0) + 1;
  const set: WorkoutSet = {
    id: crypto.randomUUID(),
    workoutId,
    exerciseId,
    position,
    weight,
    reps,
    createdAt: now,
    updatedAt: now,
  };
  await db.sets.add(set);
  return set;
}

export async function updateSet(setId: string, weight: number, reps: number) {
  await db.sets.update(setId, { weight, reps, updatedAt: Date.now() });
}

export async function deleteSet(setId: string) {
  await db.sets.delete(setId);
  await recordLocalDeletes({ setIds: [setId] });
}

export async function removeExerciseFromWorkout(workoutId: string, exerciseId: string) {
  let removedSetIds: string[] = [];
  await db.transaction('rw', [db.workoutExercises, db.sets], async () => {
    const entries = await db.workoutExercises.where('workoutId').equals(workoutId).toArray();
    const entry = entries.find((item) => item.exerciseId === exerciseId);
    if (entry) await db.workoutExercises.delete(entry.id);
    const sets = await db.sets.where('[workoutId+exerciseId]').equals([workoutId, exerciseId]).toArray();
    removedSetIds = sets.map((set) => set.id);
    await db.sets.bulkDelete(removedSetIds);
  });
  await recordLocalDeletes({ setIds: removedSetIds });
}

export async function updateWorkoutNote(workoutId: string, note: string) {
  await db.workouts.update(workoutId, { note, updatedAt: Date.now() });
}

export async function deleteWorkout(workoutId: string) {
  await db.transaction('rw', [db.workouts, db.workoutExercises, db.sets], async () => {
    await db.sets.where('workoutId').equals(workoutId).delete();
    await db.workoutExercises.where('workoutId').equals(workoutId).delete();
    await db.workouts.delete(workoutId);
  });
  await recordLocalDeletes({ workoutIds: [workoutId] });
}

export interface CustomExerciseInput {
  name: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target: string;
  steps: string[];
}

export async function createCustomExercise(input: CustomExerciseInput) {
  const now = Date.now();
  const name = input.name.trim();
  const aliasRu = input.aliasRu?.trim() || undefined;
  const nameRu = aliasRu ?? name;
  const steps = input.steps.map((step) => step.trim()).filter(Boolean);
  const exercise: Exercise = {
    id: crypto.randomUUID(),
    source: 'custom',
    name,
    nameRu,
    aliasRu,
    category: input.category,
    equipment: input.equipment,
    target: input.target,
    secondaryMuscles: [],
    instructionStepsEn: steps,
    instructionStepsRu: steps,
    isActive: true,
    searchText: buildSearchText(name, nameRu, aliasRu),
    createdAt: now,
    updatedAt: now,
  };
  await db.exercises.add(exercise);
  return exercise.id;
}

export async function updateCustomExercise(id: string, input: CustomExerciseInput) {
  const name = input.name.trim();
  const aliasRu = input.aliasRu?.trim() || undefined;
  const nameRu = aliasRu ?? name;
  const steps = input.steps.map((step) => step.trim()).filter(Boolean);
  await db.exercises.update(id, {
    name,
    nameRu,
    aliasRu,
    category: input.category,
    equipment: input.equipment,
    target: input.target,
    instructionStepsEn: steps,
    instructionStepsRu: steps,
    searchText: buildSearchText(name, nameRu, aliasRu),
    updatedAt: Date.now(),
  });
}

export async function toggleExerciseActive(id: string) {
  const exercise = await db.exercises.get(id);
  if (!exercise) return;
  await db.exercises.update(id, { isActive: !exercise.isActive, updatedAt: Date.now() });
}

export async function deleteExerciseIfUnused(id: string) {
  const usedSets = await db.sets.where('exerciseId').equals(id).count();
  if (usedSets > 0) {
    await db.exercises.update(id, { isActive: false, updatedAt: Date.now() });
    return { deleted: false as const };
  }
  await db.exercises.delete(id);
  await recordLocalDeletes({ exerciseIds: [id] });
  return { deleted: true as const };
}

export async function addWorkoutToHistory(
  workout: Workout,
  entries: WorkoutExercise[],
  sets: WorkoutSet[],
) {
  await db.transaction('rw', [db.workouts, db.workoutExercises, db.sets], async () => {
    await db.workouts.add(workout);
    if (entries.length) await db.workoutExercises.bulkAdd(entries);
    if (sets.length) await db.sets.bulkAdd(sets);
  });
}
