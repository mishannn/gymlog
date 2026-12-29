import { db } from './db';
import { formatCsv } from './csv';
import { exerciseDisplayName } from './labels';
import type {
  Workout,
  WorkoutExercise,
  WorkoutImport,
  WorkoutImportExercise,
  WorkoutSet,
} from './types';
import { todayKey } from './utils';
import { FOOD_NUTRIENT_KEYS, mealItemNutrition } from './nutrition';
import { t } from './i18n';

function exportHeaders() {
  return [
    t('transfer.date'),
    t('transfer.start'),
    t('transfer.end'),
    t('transfer.exercise'),
    t('transfer.set'),
    t('transfer.weightKg'),
    t('transfer.reps'),
    t('transfer.note'),
    t('transfer.exerciseId'),
    t('transfer.workoutId'),
  ];
}

function csvNumber(value: number) {
  return String(value).replace('.', ',');
}

export interface CsvExportResult {
  filename: string;
  content: string;
  workouts: number;
  sets: number;
}

export async function exportWorkoutsCsv(): Promise<CsvExportResult> {
  const [workouts, entries, sets, exercises] = await Promise.all([
    db.workouts.toArray(),
    db.workoutExercises.toArray(),
    db.sets.toArray(),
    db.exercises.toArray(),
  ]);

  const exerciseById = new Map(exercises.map((exercise) => [exercise.id, exercise]));
  const entriesByWorkout = new Map<string, WorkoutExercise[]>();
  for (const entry of entries) {
    const list = entriesByWorkout.get(entry.workoutId) ?? [];
    list.push(entry);
    entriesByWorkout.set(entry.workoutId, list);
  }
  const setsByExercise = new Map<string, WorkoutSet[]>();
  for (const set of sets) {
    const key = `${set.workoutId}\u0000${set.exerciseId}`;
    const list = setsByExercise.get(key) ?? [];
    list.push(set);
    setsByExercise.set(key, list);
  }

  workouts.sort(
    (a, b) =>
      a.date.localeCompare(b.date) ||
      (a.startTime ?? '').localeCompare(b.startTime ?? '') ||
      a.createdAt - b.createdAt,
  );

  const rows: string[][] = [exportHeaders()];
  let exportedSets = 0;

  for (const workout of workouts) {
    const workoutEntries = (entriesByWorkout.get(workout.id) ?? []).sort(
      (a, b) => a.position - b.position,
    );
    const base = [
      workout.date,
      workout.startTime ?? '',
      workout.endTime ?? '',
      '',
      '',
      '',
      '',
      workout.note ?? '',
      '',
      workout.id,
    ];

    if (!workoutEntries.length) {
      rows.push(base);
      continue;
    }

    for (const entry of workoutEntries) {
      const exercise = exerciseById.get(entry.exerciseId);
      if (!exercise) continue;
      const exerciseName = exerciseDisplayName(exercise);
      const exerciseSets = (setsByExercise.get(`${workout.id}\u0000${entry.exerciseId}`) ?? []).sort(
        (a, b) => a.position - b.position,
      );

      if (!exerciseSets.length) {
        rows.push([
          workout.date,
          workout.startTime ?? '',
          workout.endTime ?? '',
          exerciseName,
          '',
          '',
          '',
          workout.note ?? '',
          entry.exerciseId,
          workout.id,
        ]);
        continue;
      }

      for (const [setIndex, set] of exerciseSets.entries()) {
        rows.push([
          workout.date,
          workout.startTime ?? '',
          workout.endTime ?? '',
          exerciseName,
          String(setIndex + 1),
          csvNumber(set.weight),
          String(set.reps),
          workout.note ?? '',
          entry.exerciseId,
          workout.id,
        ]);
        exportedSets += 1;
      }
    }
  }

  return {
    filename: `gymlog-${todayKey()}.csv`,
    content: formatCsv(rows),
    workouts: workouts.length,
    sets: exportedSets,
  };
}

export interface CsvImportResult {
  workouts: number;
  sets: number;
}

export interface MealCsvExportResult {
  filename: string;
  content: string;
  meals: number;
  items: number;
}

export async function exportMealsCsv(): Promise<MealCsvExportResult> {
  const [meals, items, foods] = await Promise.all([
    db.meals.toArray(),
    db.mealItems.toArray(),
    db.foodItems.toArray(),
  ]);
  const foodById = new Map(foods.map((food) => [food.id, food]));
  const itemsByMeal = new Map<string, typeof items>();
  for (const item of items) {
    const list = itemsByMeal.get(item.mealId) ?? [];
    list.push(item);
    itemsByMeal.set(item.mealId, list);
  }
  meals.sort(
    (a, b) =>
      a.date.localeCompare(b.date) ||
      (a.time ?? '').localeCompare(b.time ?? '') ||
      a.createdAt - b.createdAt,
  );
  const rows: string[][] = [
    [
      t('transfer.date'),
      t('transfer.time'),
      t('transfer.mealType'),
      t('transfer.foodItem'),
      t('transfer.amount'),
      t('transfer.unit'),
      t('transfer.calories'),
      t('transfer.protein'),
      t('transfer.fat'),
      t('transfer.carbs'),
      t('transfer.note'),
      t('transfer.mealItemId'),
      t('transfer.mealId'),
      t('transfer.foodItemId'),
    ],
  ];
  let exportedItems = 0;
  for (const meal of meals) {
    const mealItems = (itemsByMeal.get(meal.id) ?? []).sort((a, b) => a.position - b.position);
    if (!mealItems.length) {
      rows.push([
        meal.date,
        meal.time ?? '',
        meal.mealType,
        '',
        '',
        '',
        '',
        '',
        '',
        '',
        meal.note ?? '',
        '',
        meal.id,
        '',
      ]);
      continue;
    }
    for (const item of mealItems) {
      const food = foodById.get(item.foodItemId);
      const nutrients = mealItemNutrition(food, item.amount, item.unit);
      rows.push([
        meal.date,
        meal.time ?? '',
        meal.mealType,
        food?.name ?? item.foodItemId,
        csvNumber(item.amount),
        item.unit,
        ...FOOD_NUTRIENT_KEYS.map((key) => {
          const value = nutrients[key];
          return value === null ? '' : csvNumber(value);
        }),
        meal.note ?? '',
        item.id,
        meal.id,
        item.foodItemId,
      ]);
      exportedItems += 1;
    }
  }
  return {
    filename: `gymlog-meals-${todayKey()}.csv`,
    content: formatCsv(rows),
    meals: meals.length,
    items: exportedItems,
  };
}

export async function importWorkouts(items: WorkoutImport[]): Promise<CsvImportResult> {
  if (!items.length) return { workouts: 0, sets: 0 };

  const now = Date.now();
  const workoutRows: Workout[] = [];
  const entryRows: WorkoutExercise[] = [];
  const setRows: WorkoutSet[] = [];

  items.forEach((item, workoutIndex) => {
    const workoutId = crypto.randomUUID();
    const timestamp = now + workoutIndex;
    workoutRows.push({
      id: workoutId,
      date: item.date,
      startTime: item.startTime,
      endTime: item.endTime,
      note: item.note,
      createdAt: timestamp,
      updatedAt: now,
    });

    const merged = new Map<string, WorkoutImportExercise>();
    for (const exercise of item.exercises) {
      const existing = merged.get(exercise.exerciseId);
      if (existing) existing.sets.push(...exercise.sets);
      else merged.set(exercise.exerciseId, { exerciseId: exercise.exerciseId, sets: [...exercise.sets] });
    }

    [...merged.values()].forEach((exercise, exerciseIndex) => {
      entryRows.push({
        id: crypto.randomUUID(),
        workoutId,
        exerciseId: exercise.exerciseId,
        position: exerciseIndex + 1,
        createdAt: timestamp,
        updatedAt: now,
      });

      exercise.sets.forEach((set, setIndex) => {
        setRows.push({
          id: crypto.randomUUID(),
          workoutId,
          exerciseId: exercise.exerciseId,
          position: setIndex + 1,
          weight: set.weight,
          reps: set.reps,
          createdAt: timestamp,
          updatedAt: now,
        });
      });
    });
  });

  await db.transaction('rw', [db.workouts, db.workoutExercises, db.sets], async () => {
    await db.workouts.bulkAdd(workoutRows);
    if (entryRows.length) await db.workoutExercises.bulkAdd(entryRows);
    if (setRows.length) await db.sets.bulkAdd(setRows);
  });

  return { workouts: workoutRows.length, sets: setRows.length };
}
