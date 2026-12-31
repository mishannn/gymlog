import Dexie, { type Table } from 'dexie';
import type {
  AppSetting,
  Exercise,
  FoodItem,
  Meal,
  MealItem,
  MetaRecord,
  Workout,
  WorkoutExercise,
  WorkoutSet,
} from './types';
import { formatTimeValue, toDateKey } from './utils';

class GymlogDB extends Dexie {
  exercises!: Table<Exercise, string>;
  workouts!: Table<Workout, string>;
  workoutExercises!: Table<WorkoutExercise, string>;
  sets!: Table<WorkoutSet, string>;
  foodItems!: Table<FoodItem, string>;
  meals!: Table<Meal, string>;
  mealItems!: Table<MealItem, string>;
  meta!: Table<MetaRecord, string>;
  settings!: Table<AppSetting, string>;

  constructor() {
    super('gymlog');
    this.version(1).stores({
      exercises: 'id, datasetId, source, name, category, equipment, updatedAt',
      workouts: 'id, startedAt, finishedAt, updatedAt',
      workoutExercises: 'id, workoutId, [workoutId+position], updatedAt',
      sets: 'id, workoutId, exerciseId, [workoutId+exerciseId], updatedAt',
      meta: 'key',
    });
    this.version(2)
      .stores({
        exercises: 'id, datasetId, source, name, nameRu, category, equipment, updatedAt',
        workouts: 'id, date, updatedAt',
        workoutExercises: 'id, workoutId, [workoutId+position], updatedAt',
        sets: 'id, workoutId, exerciseId, [workoutId+exerciseId], updatedAt',
        meta: 'key',
      })
      .upgrade(async (transaction) => {
        await transaction
          .table<Workout>('workouts')
          .toCollection()
          .modify((workout) => {
            const legacy = workout as Workout & { startedAt?: number; finishedAt?: number };
            const started = new Date(legacy.startedAt ?? legacy.createdAt ?? Date.now());
            workout.date = toDateKey(started);
            workout.startTime = workout.startTime ?? formatTimeValue(started);
            if (legacy.finishedAt) {
              workout.endTime = workout.endTime ?? formatTimeValue(new Date(legacy.finishedAt));
            }
            delete legacy.startedAt;
            delete legacy.finishedAt;
          });
      });
    this.version(3).stores({
      exercises: 'id, datasetId, source, name, nameRu, category, equipment, updatedAt',
      workouts: 'id, date, updatedAt',
      workoutExercises: 'id, workoutId, [workoutId+position], updatedAt',
      sets: 'id, workoutId, exerciseId, [workoutId+exerciseId], updatedAt',
      meta: 'key',
      settings: 'key',
    });
    this.version(4).stores({
      exercises: 'id, datasetId, source, name, nameRu, category, equipment, updatedAt',
      workouts: 'id, date, updatedAt',
      workoutExercises: 'id, workoutId, [workoutId+position], updatedAt',
      sets: 'id, workoutId, exerciseId, [workoutId+exerciseId], updatedAt',
      foodItems: 'id, normalizedName, isActive, updatedAt',
      meals: 'id, date, updatedAt',
      mealItems: 'id, mealId, foodItemId, [mealId+position], updatedAt',
      meta: 'key',
      settings: 'key',
    });
    this.version(5)
      .stores({
        exercises: 'id, datasetId, source, scope, name, nameRu, category, equipment, updatedAt',
        workouts: 'id, date, updatedAt',
        workoutExercises: 'id, workoutId, [workoutId+position], updatedAt',
        sets: 'id, workoutId, exerciseId, [workoutId+exerciseId], updatedAt',
        foodItems: 'id, normalizedName, scope, isActive, updatedAt',
        meals: 'id, date, updatedAt',
        mealItems: 'id, mealId, foodItemId, [mealId+position], updatedAt',
        meta: 'key',
        settings: 'key',
      })
      .upgrade(async (transaction) => {
        const ownerRecord = await transaction.table<AppSetting>('settings').get('sync.ownerId');
        const owner = typeof ownerRecord?.value === 'string' ? ownerRecord.value : undefined;
        await transaction
          .table<FoodItem>('foodItems')
          .toCollection()
          .modify((item) => {
            item.scope = item.scope ?? 'personal';
            if (owner && !item.syncOwner) item.syncOwner = owner;
          });
        await transaction
          .table<Exercise>('exercises')
          .toCollection()
          .modify((exercise) => {
            exercise.scope = exercise.scope ?? (exercise.source === 'dataset' ? 'common' : 'personal');
            if (owner && exercise.source === 'custom' && !exercise.syncOwner) {
              exercise.syncOwner = owner;
            }
          });
      });
  }
}

export const db = new GymlogDB();

let seedPromise: Promise<void> | null = null;

/**
 * Opens the local database and runs pending IndexedDB migrations. The catalog
 * itself is a synchronized replica: it is fetched separately and never seeded
 * from a bundled dataset.
 */
export function ensureSeeded() {
  seedPromise ??= db
    .open()
    .then(() => undefined)
    .catch((error) => {
      seedPromise = null;
      throw error;
    });
  return seedPromise;
}

export async function clearAllData() {
  await db.transaction(
    'rw',
    [
      db.exercises,
      db.workouts,
      db.workoutExercises,
      db.sets,
      db.foodItems,
      db.meals,
      db.mealItems,
      db.meta,
      db.settings,
    ],
    async () => {
      await Promise.all([
        db.exercises.clear(),
        db.workouts.clear(),
        db.workoutExercises.clear(),
        db.sets.clear(),
        db.foodItems.clear(),
        db.meals.clear(),
        db.mealItems.clear(),
        db.meta.clear(),
        db.settings.clear(),
      ]);
    },
  );
  seedPromise = null;
}
