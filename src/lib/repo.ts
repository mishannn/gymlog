import { db } from './db';
import { buildSearchText } from './aliases';
import type {
  Exercise,
  ExerciseSnapshot,
  FoodItem,
  FoodNutrients,
  FoodSnapshot,
  FoodUnit,
  Meal,
  MealItem,
  MealType,
  Workout,
  WorkoutExercise,
  WorkoutSet,
} from './types';
import { todayKey } from './utils';
import { recordLocalDeletes } from './sync/engine';
import {
  FOOD_NUTRIENT_KEYS,
  isFoodUnit,
  isMealType,
  isValidFoodAmount,
  isValidFoodNutrient,
  MAX_FOOD_NAME_LENGTH,
  normalizeFoodAmount,
  normalizeFoodNutrient,
  normalizeFoodName,
} from './nutrition';

function snapshotExercise(exercise: Exercise): ExerciseSnapshot {
  return {
    id: exercise.id,
    name: exercise.name,
    nameRu: exercise.nameRu,
    aliasRu: exercise.aliasRu,
    category: exercise.category,
    equipment: exercise.equipment,
    target: exercise.target,
    muscleGroup: exercise.muscleGroup,
    secondaryMuscles: [...exercise.secondaryMuscles],
    searchText: exercise.searchText,
  };
}

function snapshotFood(food: FoodItem): FoodSnapshot {
  return {
    id: food.id,
    name: food.name,
    normalizedName: food.normalizedName,
    defaultUnit: food.defaultUnit,
    calories: food.calories,
    protein: food.protein,
    fat: food.fat,
    carbs: food.carbs,
  };
}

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
  const exercise = await db.exercises.get(exerciseId);
  const entries = await db.workoutExercises.where('workoutId').equals(workoutId).toArray();
  const existing = entries.find((entry) => entry.exerciseId === exerciseId);
  if (existing) {
    if (!existing.exerciseSnapshot && exercise) {
      await db.workoutExercises.update(existing.id, {
        exerciseSnapshot: snapshotExercise(exercise),
        updatedAt: Date.now(),
      });
    }
    return existing.id;
  }

  const now = Date.now();
  const position = entries.reduce((max, entry) => Math.max(max, entry.position), 0) + 1;
  const entry: WorkoutExercise = {
    id: crypto.randomUUID(),
    workoutId,
    exerciseId,
    position,
    exerciseSnapshot: exercise ? snapshotExercise(exercise) : undefined,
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
    scope: 'personal',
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

export class FoodItemConflictError extends Error {
  existing: FoodItem;

  constructor(existing: FoodItem) {
    super('FOOD_ITEM_EXISTS');
    this.name = 'FoodItemConflictError';
    this.existing = existing;
  }
}

export interface FoodItemInput extends FoodNutrients {
  name: string;
  defaultUnit: FoodUnit;
}

function validateFoodItemInput(input: FoodItemInput) {
  const name = input.name.trim().replace(/\s+/g, ' ');
  if (!name) throw new Error('FOOD_NAME_REQUIRED');
  if (name.length > MAX_FOOD_NAME_LENGTH) throw new Error('FOOD_NAME_TOO_LONG');
  if (!isFoodUnit(input.defaultUnit)) throw new Error('INVALID_FOOD_UNIT');
  const nutrients: FoodNutrients = {
    calories: undefined,
    protein: undefined,
    fat: undefined,
    carbs: undefined,
  };
  for (const key of FOOD_NUTRIENT_KEYS) {
    const value = input[key];
    if (value === undefined) continue;
    if (!isValidFoodNutrient(key, value)) {
      throw new Error(`INVALID_FOOD_${key.toUpperCase()}`);
    }
    nutrients[key] = normalizeFoodNutrient(value);
  }
  return {
    name,
    normalizedName: normalizeFoodName(name),
    defaultUnit: input.defaultUnit,
    ...nutrients,
  };
}

function validateAmount(amount: number) {
  if (!isValidFoodAmount(amount)) throw new Error('INVALID_FOOD_AMOUNT');
  return normalizeFoodAmount(amount);
}

export async function createFoodItem(input: FoodItemInput) {
  const prepared = validateFoodItemInput(input);
  const existing = (await db.foodItems.where('normalizedName').equals(prepared.normalizedName).toArray())
    .find((item) => item.scope !== 'common');
  if (existing?.isActive) throw new FoodItemConflictError(existing);
  const now = Date.now();
  if (existing) {
    // Reuse the deleted row so historical meals keep resolving this id.
    const item: FoodItem = {
      ...existing,
      ...prepared,
      scope: 'personal',
      isActive: true,
      updatedAt: now,
    };
    await db.foodItems.put(item);
    return item;
  }
  const item: FoodItem = {
    id: crypto.randomUUID(),
    ...prepared,
    scope: 'personal',
    isActive: true,
    createdAt: now,
    updatedAt: now,
  };
  await db.foodItems.add(item);
  return item;
}

export async function updateFoodItem(id: string, input: FoodItemInput) {
  const current = await db.foodItems.get(id);
  if (!current || !current.isActive || current.scope === 'common') {
    throw new Error('FOOD_ITEM_NOT_FOUND');
  }
  const prepared = validateFoodItemInput(input);
  const existing = (await db.foodItems.where('normalizedName').equals(prepared.normalizedName).toArray())
    .find((item) => item.id !== id && item.scope !== 'common');
  if (existing) throw new FoodItemConflictError(existing);
  const next: FoodItem = {
    ...current,
    ...prepared,
    scope: 'personal',
    updatedAt: Date.now(),
  };
  await db.foodItems.put(next);
  return next;
}

export async function deleteFoodItem(id: string) {
  const current = await db.foodItems.get(id);
  if (!current) return null;
  if (current.scope === 'common') throw new Error('COMMON_FOOD_READ_ONLY');
  if (!current.isActive) return current;
  const next: FoodItem = { ...current, isActive: false, updatedAt: Date.now() };
  await db.foodItems.put(next);
  return next;
}

function validateMealFields(input: { time?: string; mealType: MealType; note?: string }) {
  if (input.time && !/^([01]\d|2[0-3]):[0-5]\d$/.test(input.time)) {
    throw new Error('INVALID_MEAL_TIME');
  }
  if (!isMealType(input.mealType)) throw new Error('INVALID_MEAL_TYPE');
  const note = input.note?.trim() || undefined;
  if (note && note.length > 2000) throw new Error('MEAL_NOTE_TOO_LONG');
  return { time: input.time || undefined, mealType: input.mealType, note };
}

export async function createMeal(input: {
  date?: string;
  time?: string;
  mealType: MealType;
  note?: string;
}) {
  const date = input.date || todayKey();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error('INVALID_MEAL_DATE');
  const fields = validateMealFields(input);
  const now = Date.now();
  const meal: Meal = {
    id: crypto.randomUUID(),
    date,
    ...fields,
    createdAt: now,
    updatedAt: now,
  };
  await db.meals.add(meal);
  return meal;
}

export async function updateMealFields(
  mealId: string,
  patch: Partial<Pick<Meal, 'date' | 'time' | 'mealType' | 'note'>>,
) {
  const current = await db.meals.get(mealId);
  if (!current) return;
  if (patch.date !== undefined && !/^\d{4}-\d{2}-\d{2}$/.test(patch.date)) {
    throw new Error('INVALID_MEAL_DATE');
  }
  const nextFields = {
    time: patch.time !== undefined ? patch.time || undefined : current.time,
    mealType: patch.mealType ?? current.mealType,
    note: patch.note !== undefined ? patch.note.trim() || undefined : current.note,
  };
  const valid = validateMealFields(nextFields);
  await db.meals.update(mealId, {
    ...(patch.date !== undefined ? { date: patch.date } : {}),
    ...valid,
    updatedAt: Date.now(),
  });
}

export async function deleteMeal(mealId: string) {
  let itemIds: string[] = [];
  await db.transaction('rw', [db.meals, db.mealItems], async () => {
    const items = await db.mealItems.where('mealId').equals(mealId).toArray();
    itemIds = items.map((item) => item.id);
    await db.mealItems.bulkDelete(itemIds);
    await db.meals.delete(mealId);
  });
  await recordLocalDeletes({ mealIds: [mealId], mealItemIds: itemIds });
}

export async function addMealItem(
  mealId: string,
  foodItemId: string,
  amount: number,
  unit: FoodUnit,
) {
  const meal = await db.meals.get(mealId);
  if (!meal) throw new Error('MEAL_NOT_FOUND');
  const foodItem = await db.foodItems.get(foodItemId);
  if (!foodItem) throw new Error('FOOD_ITEM_NOT_FOUND');
  if (!isFoodUnit(unit)) throw new Error('INVALID_FOOD_UNIT');
  const previous = await db.mealItems.where('mealId').equals(mealId).toArray();
  const existing = previous.find((item) => item.foodItemId === foodItemId);
  if (existing) {
    const nextAmount = validateAmount(amount);
    await db.mealItems.update(existing.id, {
      amount: nextAmount,
      unit,
      ...(existing.foodSnapshot ? {} : { foodSnapshot: snapshotFood(foodItem) }),
      updatedAt: Date.now(),
    });
    await db.meals.update(mealId, { updatedAt: Date.now() });
    return { ...existing, amount: nextAmount, unit };
  }
  const now = Date.now();
  const item: MealItem = {
    id: crypto.randomUUID(),
    mealId,
    foodItemId,
    position: previous.reduce((max, entry) => Math.max(max, entry.position), 0) + 1,
    amount: validateAmount(amount),
    unit,
    foodSnapshot: snapshotFood(foodItem),
    createdAt: now,
    updatedAt: now,
  };
  await db.mealItems.add(item);
  await db.meals.update(mealId, { updatedAt: now });
  return item;
}

export async function createFoodItemAndAddToMeal(
  mealId: string,
  input: FoodItemInput & { amount: number },
) {
  const prepared = validateFoodItemInput(input);
  const amount = validateAmount(input.amount);
  return db.transaction(
    'rw',
    [db.foodItems, db.meals, db.mealItems],
    async () => {
      const meal = await db.meals.get(mealId);
      if (!meal) throw new Error('MEAL_NOT_FOUND');
      const now = Date.now();
      let foodItem = (await db.foodItems
        .where('normalizedName')
        .equals(prepared.normalizedName)
        .toArray()).find((item) => item.scope !== 'common');
      if (!foodItem) {
        foodItem = {
          id: crypto.randomUUID(),
          ...prepared,
          scope: 'personal',
          isActive: true,
          createdAt: now,
          updatedAt: now,
        };
        await db.foodItems.add(foodItem);
      } else if (!foodItem.isActive) {
        foodItem = {
          ...foodItem,
          ...prepared,
          scope: 'personal',
          isActive: true,
          updatedAt: now,
        };
        await db.foodItems.put(foodItem);
      }
      const previous = await db.mealItems.where('mealId').equals(mealId).toArray();
      const existing = previous.find((item) => item.foodItemId === foodItem.id);
      if (existing) {
        const updated = {
          ...existing,
          amount,
          unit: input.defaultUnit,
          ...(existing.foodSnapshot ? {} : { foodSnapshot: snapshotFood(foodItem) }),
          updatedAt: now,
        };
        await db.mealItems.put(updated);
        await db.meals.update(mealId, { updatedAt: now });
        return { foodItem, item: updated, created: false };
      }
      const item: MealItem = {
        id: crypto.randomUUID(),
        mealId,
        foodItemId: foodItem.id,
        position: previous.reduce((max, entry) => Math.max(max, entry.position), 0) + 1,
        amount,
        unit: input.defaultUnit,
        foodSnapshot: snapshotFood(foodItem),
        createdAt: now,
        updatedAt: now,
      };
      await db.mealItems.add(item);
      await db.meals.update(mealId, { updatedAt: now });
      return { foodItem, item, created: true };
    },
  );
}

export async function updateMealItem(
  itemId: string,
  amount: number,
  unit: FoodUnit,
) {
  const current = await db.mealItems.get(itemId);
  if (!current) return;
  if (!isFoodUnit(unit)) throw new Error('INVALID_FOOD_UNIT');
  const now = Date.now();
  await db.transaction('rw', [db.meals, db.mealItems], async () => {
    await db.mealItems.update(itemId, { amount: validateAmount(amount), unit, updatedAt: now });
    await db.meals.update(current.mealId, { updatedAt: now });
  });
}

export async function getLastMealItemForFood(foodItemId: string) {
  const items = await db.mealItems.where('foodItemId').equals(foodItemId).toArray();
  if (!items.length) return null;
  items.sort((a, b) => a.updatedAt - b.updatedAt);
  return items[items.length - 1];
}

export async function deleteMealItem(itemId: string) {
  const current = await db.mealItems.get(itemId);
  if (!current) return;
  await db.transaction('rw', [db.meals, db.mealItems], async () => {
    await db.mealItems.delete(itemId);
    await db.meals.update(current.mealId, { updatedAt: Date.now() });
  });
  await recordLocalDeletes({ mealItemIds: [itemId] });
}
