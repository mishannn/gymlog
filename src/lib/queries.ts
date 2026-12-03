import { useLiveQuery } from 'dexie-react-hooks';
import { db } from './db';
import { exerciseDisplayName } from './labels';
import { normalizeProfile, PROFILE_KEY } from './profile';
import type { Exercise, Workout, WorkoutExercise, WorkoutSet } from './types';
import { startOfWeekKey, todayKey, workoutTimestamp } from './utils';
import { useI18n } from './i18n';

export interface WorkoutBundleItem {
  entry: WorkoutExercise;
  exercise: Exercise;
  sets: WorkoutSet[];
}

export interface WorkoutBundle {
  workout: Workout;
  items: WorkoutBundleItem[];
}

export interface WorkoutSummary {
  workout: Workout;
  exerciseNames: string[];
  setCount: number;
  volume: number;
}

export interface ExerciseStats {
  points: Array<{ ts: number; maxWeight: number; volume: number; totalReps: number; maxReps: number }>;
  pr: number;
  prReps: number;
  totalWorkouts: number;
  usesWeight: boolean;
}

export function useAllExercises() {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const exercises = await db.exercises.toArray();
    return exercises
      .filter((exercise) => exercise.isActive)
      .sort((a, b) =>
        exerciseDisplayName(a).localeCompare(
          exerciseDisplayName(b),
          locale === 'ru' ? 'ru' : 'en',
        ),
      );
  }, [locale]);
}

export function useAllExercisesIncludingHidden() {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const exercises = await db.exercises.toArray();
    return exercises.sort((a, b) =>
      exerciseDisplayName(a).localeCompare(
        exerciseDisplayName(b),
        locale === 'ru' ? 'ru' : 'en',
      ),
    );
  }, [locale]);
}

export function useExerciseById(exerciseId?: string) {
  return useLiveQuery(async () => {
    if (!exerciseId) return null;
    return (await db.exercises.get(exerciseId)) ?? null;
  }, [exerciseId]);
}

export function useWorkoutBundle(workoutId?: string) {
  return useLiveQuery(async () => {
    if (!workoutId) return null;
    const workout = await db.workouts.get(workoutId);
    if (!workout) return null;
    const entries = await db.workoutExercises.where('workoutId').equals(workoutId).toArray();
    const sets = await db.sets.where('workoutId').equals(workoutId).toArray();
    const exerciseIds = [...new Set(entries.map((entry) => entry.exerciseId))];
    const exercises = (await db.exercises.bulkGet(exerciseIds)).filter(
      (exercise): exercise is Exercise => Boolean(exercise),
    );
    const exerciseMap = new Map(exercises.map((exercise) => [exercise.id, exercise]));

    const sortedEntries = entries.sort((a, b) => a.position - b.position);
    const items: WorkoutBundleItem[] = [];
    for (const entry of sortedEntries) {
      const exercise = exerciseMap.get(entry.exerciseId);
      if (!exercise) continue;
      items.push({
        entry,
        exercise,
        sets: sets
          .filter((set) => set.exerciseId === entry.exerciseId)
          .sort((a, b) => a.position - b.position),
      });
    }
    return { workout, items };
  }, [workoutId]);
}

export function useWorkoutSummaries(limit?: number) {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const workouts = await db.workouts.orderBy('date').reverse().toArray();
    workouts.sort(
      (a, b) =>
        b.date.localeCompare(a.date) ||
        (b.startTime ?? '').localeCompare(a.startTime ?? '') ||
        b.createdAt - a.createdAt,
    );
    const selected = typeof limit === 'number' ? workouts.slice(0, limit) : workouts;
    const ids = selected.map((workout) => workout.id);
    if (!ids.length) return [] as WorkoutSummary[];

    const entries = await db.workoutExercises.where('workoutId').anyOf(ids).toArray();
    const sets = await db.sets.where('workoutId').anyOf(ids).toArray();
    const exerciseIds = [...new Set(entries.map((entry) => entry.exerciseId))];
    const exercises = (await db.exercises.bulkGet(exerciseIds)).filter(
      (exercise): exercise is Exercise => Boolean(exercise),
    );
    const exerciseMap = new Map(exercises.map((exercise) => [exercise.id, exercise]));

    return selected.map((workout): WorkoutSummary => {
      const workoutEntries = entries
        .filter((entry) => entry.workoutId === workout.id)
        .sort((a, b) => a.position - b.position);
      const workoutSets = sets.filter((set) => set.workoutId === workout.id);
      const exerciseNames: string[] = [];
      for (const entry of workoutEntries) {
        const exercise = exerciseMap.get(entry.exerciseId);
        if (!exercise) continue;
        const name = exerciseDisplayName(exercise);
        if (!exerciseNames.includes(name)) exerciseNames.push(name);
      }
      return {
        workout,
        exerciseNames,
        setCount: workoutSets.length,
        volume: workoutSets.reduce((sum, set) => sum + set.weight * set.reps, 0),
      };
    });
  }, [limit, locale]);
}

export function useWorkoutCount() {
  return useLiveQuery(() => db.workouts.count(), []);
}

export function useWeekStats() {
  return useLiveQuery(async () => {
    const weekStart = startOfWeekKey();
    const today = todayKey();
    const workouts = (await db.workouts.toArray()).filter(
      (workout) => workout.date >= weekStart && workout.date <= today,
    );
    if (!workouts.length) return { workouts: 0, sets: 0, volume: 0 };
    const sets = await db.sets
      .where('workoutId')
      .anyOf(workouts.map((workout) => workout.id))
      .toArray();
    return {
      workouts: workouts.length,
      sets: sets.length,
      volume: sets.reduce((sum, set) => sum + set.weight * set.reps, 0),
    };
  }, []);
}

export function useExerciseStats(exerciseId?: string) {
  return useLiveQuery(async () => {
    if (!exerciseId) return null;
    const sets = await db.sets.where('exerciseId').equals(exerciseId).toArray();
    if (!sets.length) {
      return {
        points: [],
        pr: 0,
        prReps: 0,
        totalWorkouts: 0,
        usesWeight: false,
      } as ExerciseStats;
    }

    const workoutIds = [...new Set(sets.map((set) => set.workoutId))];
    const workouts = (await db.workouts.bulkGet(workoutIds)).filter(
      (workout): workout is Workout => Boolean(workout),
    );

    const points = workouts
      .map((workout) => {
        const workoutSets = sets.filter((set) => set.workoutId === workout.id);
        return {
          ts: workoutTimestamp(workout),
          maxWeight: Math.max(...workoutSets.map((set) => set.weight)),
          volume: workoutSets.reduce((sum, set) => sum + set.weight * set.reps, 0),
          totalReps: workoutSets.reduce((sum, set) => sum + set.reps, 0),
          maxReps: Math.max(...workoutSets.map((set) => set.reps)),
        };
      })
      .sort((a, b) => a.ts - b.ts);

    return {
      points,
      pr: points.length ? Math.max(...points.map((point) => point.maxWeight)) : 0,
      prReps: points.length ? Math.max(...points.map((point) => point.maxReps)) : 0,
      totalWorkouts: points.length,
      usesWeight: points.some((point) => point.maxWeight > 0),
    } as ExerciseStats;
  }, [exerciseId]);
}

export function useRecentExercises(limit = 6) {
  return useLiveQuery(async () => {
    const sets = await db.sets.orderBy('updatedAt').reverse().limit(400).toArray();
    const ids: string[] = [];
    for (const set of sets) {
      if (!ids.includes(set.exerciseId)) ids.push(set.exerciseId);
      if (ids.length >= limit) break;
    }
    if (!ids.length) return [] as Exercise[];
    const exercises = (await db.exercises.bulkGet(ids)).filter(
      (exercise): exercise is Exercise => Boolean(exercise) && exercise!.isActive,
    );
    const map = new Map(exercises.map((exercise) => [exercise.id, exercise]));
    return ids.map((id) => map.get(id)).filter((exercise): exercise is Exercise => Boolean(exercise));
  }, [limit]);
}

export function useLastSetForExercise(exerciseId?: string) {
  return useLiveQuery(async () => {
    if (!exerciseId) return null;
    const sets = await db.sets.where('exerciseId').equals(exerciseId).toArray();
    if (!sets.length) return null;
    sets.sort((a, b) => a.updatedAt - b.updatedAt);
    return sets[sets.length - 1];
  }, [exerciseId]);
}

export function useProfile() {
  return useLiveQuery(async () => {
    const record = await db.settings.get(PROFILE_KEY);
    return normalizeProfile(record?.value);
  }, []);
}

export interface CoachData {
  exercises: Exercise[];
  workouts: Workout[];
  sets: WorkoutSet[];
}

/** Data needed by the coach: only exercises that already appear in sets. */
export function useCoachData() {
  return useLiveQuery(async () => {
    const [workouts, sets] = await Promise.all([
      db.workouts.toArray(),
      db.sets.toArray(),
    ]);
    const exerciseIds = [...new Set(sets.map((set) => set.exerciseId))];
    const exercises = (
      exerciseIds.length ? await db.exercises.bulkGet(exerciseIds) : []
    ).filter((exercise): exercise is Exercise => Boolean(exercise));
    return { exercises, workouts, sets } as CoachData;
  }, []);
}
