import { useLiveQuery } from 'dexie-react-hooks';
import { db } from './db';
import { exerciseDisplayName } from './labels';
import { normalizeProfile, PROFILE_KEY } from './profile';
import { summarizeMealCalories } from './nutrition';
import type {
  Exercise,
  FoodItem,
  Meal,
  MealItem,
  Workout,
  WorkoutExercise,
  WorkoutSet,
} from './types';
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

export interface MealBundleItem {
  item: MealItem;
  foodItem: FoodItem;
}

export interface MealBundle {
  meal: Meal;
  items: MealBundleItem[];
}

export interface MealSummary {
  meal: Meal;
  foodNames: string[];
  itemCount: number;
  calories: number | null;
  caloriesIncomplete: boolean;
}

export type JournalSummary =
  | { kind: 'workout'; workout: WorkoutSummary }
  | { kind: 'meal'; meal: MealSummary };

export function useFoodItems(includeArchived = false) {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const items = await db.foodItems.toArray();
    return items
      .filter((item) => includeArchived || item.isActive)
      .sort((a, b) => a.name.localeCompare(b.name, locale === 'ru' ? 'ru' : 'en'));
  }, [includeArchived, locale]);
}

export function useFoodUsageCounts() {
  return useLiveQuery(async () => {
    const items = await db.mealItems.toArray();
    const counts = new Map<string, number>();
    for (const item of items) counts.set(item.foodItemId, (counts.get(item.foodItemId) ?? 0) + 1);
    return counts;
  }, []);
}

export function useMealBundle(mealId?: string) {
  return useLiveQuery(async () => {
    if (!mealId) return null;
    const meal = await db.meals.get(mealId);
    if (!meal) return null;
    const items = (await db.mealItems.where('mealId').equals(mealId).toArray()).sort(
      (a, b) => a.position - b.position || a.createdAt - b.createdAt,
    );
    const foodIds = [...new Set(items.map((item) => item.foodItemId))];
    const foodItems = (await db.foodItems.bulkGet(foodIds)).filter(
      (item): item is FoodItem => Boolean(item),
    );
    const map = new Map(foodItems.map((item) => [item.id, item]));
    return {
      meal,
      items: items
        .map((item) => {
          const foodItem = map.get(item.foodItemId);
          return foodItem ? { item, foodItem } : null;
        })
        .filter((entry): entry is MealBundleItem => Boolean(entry)),
    } satisfies MealBundle;
  }, [mealId]);
}

export function useMealSummaries(limit?: number) {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const meals = await db.meals.orderBy('date').reverse().toArray();
    meals.sort(
      (a, b) =>
        b.date.localeCompare(a.date) ||
        (b.time ?? '').localeCompare(a.time ?? '') ||
        b.createdAt - a.createdAt,
    );
    const selected = typeof limit === 'number' ? meals.slice(0, limit) : meals;
    const ids = selected.map((meal) => meal.id);
    if (!ids.length) return [] as MealSummary[];
    const [items, foodItems] = await Promise.all([
      db.mealItems.where('mealId').anyOf(ids).toArray(),
      db.foodItems.toArray(),
    ]);
    const foodMap = new Map(foodItems.map((item) => [item.id, item]));
    return selected.map((meal): MealSummary => {
      const mealItems = items
        .filter((item) => item.mealId === meal.id)
        .sort((a, b) => a.position - b.position);
      const foodNames: string[] = [];
      for (const item of mealItems) {
        const food = foodMap.get(item.foodItemId);
        if (food && !foodNames.includes(food.name)) foodNames.push(food.name);
      }
      const calories = summarizeMealCalories(mealItems, foodMap);
      return {
        meal,
        foodNames,
        itemCount: mealItems.length,
        calories: calories.total,
        caloriesIncomplete: calories.incomplete,
      };
    });
  }, [limit, locale]);
}

export function useJournalSummaries(limit?: number) {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const [workouts, meals] = await Promise.all([
      db.workouts.orderBy('date').reverse().toArray(),
      db.meals.orderBy('date').reverse().toArray(),
    ]);
    if (!workouts.length && !meals.length) return [] as JournalSummary[];

    const workoutIds = workouts.map((workout) => workout.id);
    const mealIds = meals.map((meal) => meal.id);
    const [entries, sets, mealItems, foodItems, exercises] = await Promise.all([
      workoutIds.length ? db.workoutExercises.where('workoutId').anyOf(workoutIds).toArray() : [],
      workoutIds.length ? db.sets.where('workoutId').anyOf(workoutIds).toArray() : [],
      mealIds.length ? db.mealItems.where('mealId').anyOf(mealIds).toArray() : [],
      db.foodItems.toArray(),
      db.exercises.toArray(),
    ]);
    const exerciseMap = new Map(exercises.map((exercise) => [exercise.id, exercise]));
    const foodMap = new Map(foodItems.map((food) => [food.id, food]));

    const workoutSummaries: WorkoutSummary[] = workouts.map((workout) => {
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

    const mealSummaries: MealSummary[] = meals.map((meal) => {
      const items = mealItems
        .filter((item) => item.mealId === meal.id)
        .sort((a, b) => a.position - b.position);
      const foodNames: string[] = [];
      for (const item of items) {
        const food = foodMap.get(item.foodItemId);
        if (food && !foodNames.includes(food.name)) foodNames.push(food.name);
      }
      const calories = summarizeMealCalories(items, foodMap);
      return {
        meal,
        foodNames,
        itemCount: items.length,
        calories: calories.total,
        caloriesIncomplete: calories.incomplete,
      };
    });

    const combined: JournalSummary[] = [
      ...workoutSummaries.map((workout) => ({ kind: 'workout' as const, workout })),
      ...mealSummaries.map((meal) => ({ kind: 'meal' as const, meal })),
    ];
    combined.sort((a, b) => {
      const left = a.kind === 'workout' ? a.workout.workout : a.meal.meal;
      const right = b.kind === 'workout' ? b.workout.workout : b.meal.meal;
      const leftTime =
        a.kind === 'workout' ? a.workout.workout.startTime ?? '' : a.meal.meal.time ?? '';
      const rightTime =
        b.kind === 'workout' ? b.workout.workout.startTime ?? '' : b.meal.meal.time ?? '';
      return (
        right.date.localeCompare(left.date) ||
        rightTime.localeCompare(leftTime) ||
        right.createdAt - left.createdAt
      );
    });
    return typeof limit === 'number' ? combined.slice(0, limit) : combined;
  }, [limit, locale]);
}

export function useRecentFoodItems(limit = 6) {
  const { locale } = useI18n();
  return useLiveQuery(async () => {
    const recent = await db.mealItems.orderBy('updatedAt').reverse().limit(400).toArray();
    const ids: string[] = [];
    for (const item of recent) {
      if (!ids.includes(item.foodItemId)) ids.push(item.foodItemId);
      if (ids.length >= limit) break;
    }
    if (!ids.length) return [] as FoodItem[];
    const items = (await db.foodItems.bulkGet(ids)).filter(
      (item): item is FoodItem => Boolean(item) && item!.isActive,
    );
    const map = new Map(items.map((item) => [item.id, item]));
    return ids
      .map((id) => map.get(id))
      .filter((item): item is FoodItem => Boolean(item))
      .sort((a, b) => a.name.localeCompare(b.name, locale === 'ru' ? 'ru' : 'en'));
  }, [limit, locale]);
}

export function useLastMealItemForFood(foodItemId?: string) {
  return useLiveQuery(async () => {
    if (!foodItemId) return null;
    const items = await db.mealItems.where('foodItemId').equals(foodItemId).toArray();
    if (!items.length) return null;
    items.sort((a, b) => a.updatedAt - b.updatedAt);
    return items[items.length - 1];
  }, [foodItemId]);
}

export function useMealCount() {
  return useLiveQuery(() => db.meals.count(), []);
}

export interface TodayNutrition {
  meals: number;
  calories: number | null;
  caloriesIncomplete: boolean;
}

export function useTodayNutrition() {
  return useLiveQuery(async () => {
    const today = todayKey();
    const meals = await db.meals.where('date').equals(today).toArray();
    if (!meals.length) {
      return { meals: 0, calories: null, caloriesIncomplete: false } satisfies TodayNutrition;
    }
    const [items, foodItems] = await Promise.all([
      db.mealItems.where('mealId').anyOf(meals.map((meal) => meal.id)).toArray(),
      db.foodItems.toArray(),
    ]);
    const foodMap = new Map(foodItems.map((food) => [food.id, food]));
    const calories = summarizeMealCalories(items, foodMap);
    return {
      meals: meals.length,
      calories: calories.total,
      caloriesIncomplete: calories.incomplete,
    } satisfies TodayNutrition;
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
