import Dexie, { type Table } from 'dexie';
import { getAlias, buildSearchText } from './aliases';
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
  }
}

export const db = new GymlogDB();

const SEED_VERSION = 3;
const DATASET_URL = `${import.meta.env.BASE_URL}data/exercises.json`;

interface RawExercise {
  id: string;
  name: string;
  name_ru?: string;
  category: string;
  equipment: string;
  target: string;
  muscle_group: string;
  secondary_muscles: string[];
  steps_en?: string[];
  steps_ru: string[];
  image: string;
  gif: string;
  attribution: string;
}

let seedPromise: Promise<void> | null = null;

export function ensureSeeded() {
  seedPromise ??= seedExercises().catch((error) => {
    seedPromise = null;
    throw error;
  });
  return seedPromise;
}

async function seedExercises() {
  const seedVersion = await db.meta.get('seedVersion');
  const count = await db.exercises.count();
  if (seedVersion?.value === SEED_VERSION && count > 1000) return;

  const response = await fetch(DATASET_URL);
  if (!response.ok) {
    throw new Error(`Could not load the exercise catalog (${response.status})`);
  }
  const raw = (await response.json()) as RawExercise[];

  const existing = await db.exercises.where('source').equals('dataset').toArray();
  const existingById = new Map(existing.map((exercise) => [exercise.id, exercise]));
  const now = Date.now();

  const records: Exercise[] = raw.map((item) => {
    const id = `ds-${item.id}`;
    const aliasRu = getAlias(item.name);
    const nameRu = item.name_ru;
    const previous = existingById.get(id);
    return {
      id,
      datasetId: item.id,
      source: 'dataset',
      name: item.name,
      nameRu,
      aliasRu,
      category: item.category,
      equipment: item.equipment,
      target: item.target,
      muscleGroup: item.muscle_group,
      secondaryMuscles: item.secondary_muscles ?? [],
      instructionStepsEn: item.steps_en ?? [],
      instructionStepsRu: item.steps_ru ?? [],
      imagePath: item.image,
      gifPath: item.gif,
      attribution: item.attribution,
      isActive: previous ? previous.isActive : true,
      searchText: buildSearchText(item.name, nameRu, aliasRu),
      createdAt: previous?.createdAt ?? now,
      updatedAt: now,
    };
  });

  await db.transaction('rw', db.exercises, db.meta, async () => {
    await db.exercises.bulkPut(records);
    await db.meta.put({ key: 'seedVersion', value: SEED_VERSION });
  });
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
