import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { db, clearAllData } from './db';
import { syncCommonCatalog } from './catalog/common';
import {
  addExerciseToWorkout,
  addMealItem,
  createCustomExercise,
  createFoodItem,
  createMeal,
  createWorkout,
  createWorkoutWithExercise,
  deleteFoodItem,
  updateFoodItem,
} from './repo';
import type { FoodItem } from './types';
import { canSeeCatalogRecord } from './queries';
import { mediaUrl } from './labels';

function response(payload: unknown, ok = true) {
  return Promise.resolve({
    ok,
    json: () => Promise.resolve(payload),
  } as Response);
}

describe('common catalog replica', () => {
  beforeEach(async () => {
    await clearAllData();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('stores the common catalog, preserves hidden flags and keeps personal foods', async () => {
    const personal = await createFoodItem({ name: 'Мой творог', defaultUnit: 'g', calories: 120 });
    await db.exercises.put({
      id: 'ds-1',
      datasetId: '1',
      source: 'dataset',
      scope: 'common',
      name: 'Old press',
      nameRu: 'Жим',
      category: 'chest',
      equipment: 'barbell',
      target: 'pectorals',
      secondaryMuscles: [],
      instructionStepsEn: [],
      instructionStepsRu: [],
      isActive: false,
      searchText: 'old press жим',
      createdAt: 1,
      updatedAt: 1,
    });

    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        response({
          revision: 'r1',
          unchanged: false,
          exercises: [
            {
              id: 'ds-1',
              datasetId: '1',
              name: 'Bench Press',
              nameRu: 'Жим лёжа',
              category: 'chest',
              equipment: 'barbell',
              target: 'pectorals',
              muscleGroup: 'chest',
              secondaryMuscles: ['triceps'],
              instructionStepsRu: ['Шаг'],
              instructionStepsEn: [],
              gifPath: 'https://example.test/a.gif',
              createdAt: 10,
              updatedAt: 20,
            },
          ],
          foods: [
            {
              id: 'cf-apple',
              name: 'Яблоко',
              normalizedName: 'яблоко',
              defaultUnit: 'g',
              calories: 52,
              createdAt: 30,
              updatedAt: 40,
            },
          ],
        }),
      ),
    );

    const result = await syncCommonCatalog({ force: true });
    expect(result.status).toBe('updated');

    const exercise = await db.exercises.get('ds-1');
    expect(exercise?.scope).toBe('common');
    expect(exercise?.nameRu).toBe('Жим лёжа');
    // The user hid this common exercise before the refresh; it stays hidden.
    expect(exercise?.isActive).toBe(false);
    expect(exercise?.secondaryMuscles).toEqual(['triceps']);

    const commonFood = await db.foodItems.get('cf-apple');
    expect(commonFood?.scope).toBe('common');
    expect(commonFood?.calories).toBe(52);

    // Personal records are not touched by the common replica.
    expect(await db.foodItems.get(personal.id)).toBeTruthy();

    // The second call with the same known revision downloads no rows.
    const fetchMock = vi.mocked(globalThis.fetch);
    fetchMock.mockImplementationOnce(() =>
      response({ revision: 'r1', unchanged: true, exercises: [], foods: [] }),
    );
    const unchanged = await syncCommonCatalog();
    expect(unchanged.status).toBe('unchanged');
    const calledUrl = String(fetchMock.mock.calls.at(-1)?.[0]);
    expect(calledUrl).toContain('knownRevision=r1');
  });

  it('resolves both absolute server media URLs and legacy relative dataset paths', () => {
    const absolute =
      'https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/videos/0001-2gPfomN.gif';
    expect(mediaUrl(absolute)).toBe(absolute);
    expect(mediaUrl('videos/0001-2gPfomN.gif')).toBe(
      'https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/videos/0001-2gPfomN.gif',
    );
    expect(mediaUrl(undefined)).toBeUndefined();
  });

  it('marks common rows missing from the server snapshot as inactive', async () => {
    await db.exercises.put({
      id: 'ds-old',
      source: 'dataset',
      scope: 'common',
      name: 'Removed',
      category: 'chest',
      equipment: 'barbell',
      target: 'pectorals',
      secondaryMuscles: [],
      instructionStepsEn: [],
      instructionStepsRu: [],
      isActive: true,
      searchText: 'removed',
      createdAt: 1,
      updatedAt: 1,
    });
    vi.stubGlobal(
      'fetch',
      vi.fn(() => response({ revision: 'r2', unchanged: false, exercises: [], foods: [] })),
    );

    await syncCommonCatalog({ force: true });
    expect((await db.exercises.get('ds-old'))?.isActive).toBe(false);
  });

  it('does not overwrite the replica when the server is unavailable', async () => {
    await db.exercises.add({
      id: 'ds-cached',
      source: 'dataset',
      scope: 'common',
      name: 'Cached',
      category: 'chest',
      equipment: 'barbell',
      target: 'pectorals',
      secondaryMuscles: [],
      instructionStepsEn: [],
      instructionStepsRu: [],
      isActive: true,
      searchText: 'cached',
      createdAt: 1,
      updatedAt: 1,
    });
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new Error('offline'))));

    const result = await syncCommonCatalog({ force: true });
    expect(result.status).toBe('error');
    expect(await db.exercises.get('ds-cached')).toBeTruthy();
  });
});

describe('catalog scope and diary snapshots', () => {
  beforeEach(async () => {
    await clearAllData();
  });

  it('shows common records to everyone, personal records only to their owner, and keeps local drafts', () => {
    expect(canSeeCatalogRecord({ scope: 'common' }, null)).toBe(true);
    expect(canSeeCatalogRecord({ source: 'dataset' }, null)).toBe(true);
    expect(canSeeCatalogRecord({ scope: 'personal', syncOwner: 'user-a' }, null)).toBe(false);
    expect(canSeeCatalogRecord({ scope: 'personal', syncOwner: 'user-a' }, 'user-b')).toBe(false);
    expect(canSeeCatalogRecord({ scope: 'personal', syncOwner: 'user-a' }, 'user-a')).toBe(true);
    expect(canSeeCatalogRecord({ scope: 'personal' }, null)).toBe(true);
  });

  it('keeps common foods read-only', async () => {
    const common: FoodItem = {
      id: 'cf-1',
      name: 'Общий продукт',
      normalizedName: 'общий продукт',
      defaultUnit: 'g',
      scope: 'common',
      isActive: true,
      createdAt: 1,
      updatedAt: 1,
    };
    await db.foodItems.put(common);
    await expect(deleteFoodItem(common.id)).rejects.toThrow('COMMON_FOOD_READ_ONLY');
    await expect(
      updateFoodItem(common.id, { name: 'Нельзя', defaultUnit: 'g' }),
    ).rejects.toThrow('FOOD_ITEM_NOT_FOUND');
  });

  it('captures exercise and food snapshots when diary entries are created', async () => {
    const exercise = await createCustomExercise({
      name: 'My press',
      aliasRu: 'Мой жим',
      category: 'chest',
      equipment: 'barbell',
      target: 'pectorals',
      steps: [],
    });
    const workoutId = await createWorkout();
    await addExerciseToWorkout(workoutId, exercise);
    const entry = await db.workoutExercises.where('workoutId').equals(workoutId).first();
    expect(entry?.exerciseSnapshot?.name).toBe('My press');
    expect(entry?.exerciseSnapshot?.nameRu).toBe('Мой жим');

    const food = await createFoodItem({
      name: 'Творог',
      defaultUnit: 'g',
      calories: 121,
      protein: 18,
    });
    const meal = await createMeal({ mealType: 'breakfast' });
    await addMealItem(meal.id, food.id, 180, 'g');
    const item = await db.mealItems.where('mealId').equals(meal.id).first();
    expect(item?.foodSnapshot?.name).toBe('Творог');
    expect(item?.foodSnapshot?.calories).toBe(121);

    // Renaming the live catalog entry does not alter the saved snapshot.
    await db.foodItems.update(food.id, { name: 'Другой творог', calories: 999 });
    const saved = await db.mealItems.get(item!.id);
    expect(saved?.foodSnapshot?.name).toBe('Творог');
    expect(saved?.foodSnapshot?.calories).toBe(121);
  });

  it('creates an exercise workout with a snapshot', async () => {
    const exercise = await createCustomExercise({
      name: 'Row',
      category: 'back',
      equipment: 'barbell',
      target: 'upper back',
      steps: [],
    });
    const workoutId = await createWorkoutWithExercise(exercise);
    const entry = await db.workoutExercises.where('workoutId').equals(workoutId).first();
    expect(entry?.exerciseSnapshot?.name).toBe('Row');
  });
});
