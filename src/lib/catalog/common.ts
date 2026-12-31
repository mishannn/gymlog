import { db } from '../db';
import { getAlias, buildSearchText } from '../aliases';
import { normalizeFoodName } from '../nutrition';
import { API_URL } from '../sync/config';
import type { Exercise, FoodItem, FoodUnit } from '../types';

const REVISION_KEY = 'catalog.commonRevision';
const SYNCED_AT_KEY = 'catalog.commonSyncedAt';
const MIN_RETRY_MS = 5_000;

interface CommonExercisePayload {
  id: string;
  datasetId?: string | null;
  name: string;
  nameRu?: string | null;
  category: string;
  equipment: string;
  target?: string | null;
  muscleGroup?: string | null;
  secondaryMuscles?: string[] | null;
  instructionStepsRu?: string[] | null;
  instructionStepsEn?: string[] | null;
  gifPath?: string | null;
  imagePath?: string | null;
  attribution?: string | null;
  createdAt?: number;
  updatedAt?: number;
}

interface CommonFoodPayload {
  id: string;
  name: string;
  normalizedName?: string;
  defaultUnit?: string;
  calories?: number | null;
  protein?: number | null;
  fat?: number | null;
  carbs?: number | null;
  createdAt?: number;
  updatedAt?: number;
}

interface CommonCatalogPayload {
  revision: string;
  unchanged: boolean;
  exercises?: CommonExercisePayload[];
  foods?: CommonFoodPayload[];
}

function isFoodUnit(value: unknown): value is FoodUnit {
  return value === 'g' || value === 'ml' || value === 'pcs';
}

function finiteOrUndefined(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

function mapExercise(item: CommonExercisePayload, previous: Exercise | undefined, now: number): Exercise {
  const nameRu = item.nameRu?.trim() || undefined;
  const aliasRu = getAlias(item.name) || undefined;
  const gifPath = item.gifPath ?? undefined;
  return {
    id: item.id,
    datasetId: item.datasetId ?? undefined,
    source: 'dataset',
    scope: 'common',
    name: item.name,
    nameRu,
    aliasRu,
    category: item.category,
    equipment: item.equipment,
    target: item.target ?? '',
    muscleGroup: item.muscleGroup ?? undefined,
    secondaryMuscles: item.secondaryMuscles ?? [],
    instructionStepsEn: item.instructionStepsEn ?? [],
    instructionStepsRu: item.instructionStepsRu ?? [],
    imagePath: item.imagePath ?? gifPath,
    gifPath,
    attribution: item.attribution ?? undefined,
    // A hidden common exercise stays hidden across catalog refreshes.
    isActive: previous ? previous.isActive : true,
    searchText: buildSearchText(item.name, nameRu, aliasRu),
    createdAt: previous?.createdAt ?? item.createdAt ?? now,
    updatedAt: item.updatedAt ?? now,
  };
}

function mapFood(item: CommonFoodPayload, previous: FoodItem | undefined, now: number): FoodItem {
  const defaultUnit = isFoodUnit(item.defaultUnit) ? item.defaultUnit : 'g';
  return {
    id: item.id,
    name: item.name,
    normalizedName: item.normalizedName || normalizeFoodName(item.name),
    defaultUnit,
    calories: finiteOrUndefined(item.calories),
    protein: finiteOrUndefined(item.protein),
    fat: finiteOrUndefined(item.fat),
    carbs: finiteOrUndefined(item.carbs),
    scope: 'common',
    // Common foods are read-only for users; hide state is local only.
    isActive: previous ? previous.isActive : true,
    createdAt: previous?.createdAt ?? item.createdAt ?? now,
    updatedAt: item.updatedAt ?? now,
  };
}

export interface CommonCatalogResult {
  status: 'updated' | 'unchanged' | 'skipped' | 'error';
  revision?: string;
}

/**
 * Pulls the read-only common catalog. The server remains the source of truth;
 * this client never writes common entries. A failed refresh keeps the local
 * replica intact for offline use.
 */
export async function syncCommonCatalog(options: { force?: boolean } = {}): Promise<CommonCatalogResult> {
  if (!API_URL) return { status: 'skipped' };
  const known = await db.settings.get(REVISION_KEY);
  const knownRevision = typeof known?.value === 'string' ? known.value : '';
  const url = new URL(`${API_URL}/api/catalog/common`);
  if (knownRevision && !options.force) url.searchParams.set('knownRevision', knownRevision);

  let response: Response;
  try {
    response = await fetch(url.toString(), {
      method: 'GET',
      credentials: 'omit',
      cache: 'no-store',
      headers: { accept: 'application/json' },
    });
  } catch {
    return { status: 'error' };
  }
  if (!response.ok) return { status: 'error' };

  let payload: CommonCatalogPayload;
  try {
    payload = (await response.json()) as CommonCatalogPayload;
  } catch {
    return { status: 'error' };
  }
  if (!payload || typeof payload.revision !== 'string') return { status: 'error' };

  if (payload.unchanged) {
    await db.settings.put({ key: SYNCED_AT_KEY, value: Date.now() });
    return { status: 'unchanged', revision: payload.revision };
  }

  const now = Date.now();
  const incomingExercises = payload.exercises ?? [];
  const incomingFoods = payload.foods ?? [];

  await db.transaction('rw', [db.exercises, db.foodItems, db.settings], async () => {
    const existingExercises = await db.exercises.where('source').equals('dataset').toArray();
    const exerciseById = new Map(existingExercises.map((exercise) => [exercise.id, exercise]));
    const incomingExerciseIds = new Set(incomingExercises.map((item) => item.id));
    const nextExercises = incomingExercises.map((item) =>
      mapExercise(item, exerciseById.get(item.id), now),
    );
    if (nextExercises.length) await db.exercises.bulkPut(nextExercises);
    const removedExercises = existingExercises
      .filter((exercise) => !incomingExerciseIds.has(exercise.id) && exercise.isActive)
      .map((exercise) => ({ ...exercise, isActive: false, scope: 'common' as const }));
    if (removedExercises.length) await db.exercises.bulkPut(removedExercises);

    const existingFoods = await db.foodItems.where('scope').equals('common').toArray();
    const foodById = new Map(existingFoods.map((food) => [food.id, food]));
    const incomingFoodIds = new Set(incomingFoods.map((item) => item.id));
    const nextFoods = incomingFoods.map((item) => mapFood(item, foodById.get(item.id), now));
    if (nextFoods.length) await db.foodItems.bulkPut(nextFoods);
    const removedFoods = existingFoods
      .filter((food) => !incomingFoodIds.has(food.id) && food.isActive)
      .map((food) => ({ ...food, isActive: false }));
    if (removedFoods.length) await db.foodItems.bulkPut(removedFoods);

    await db.settings.put({ key: REVISION_KEY, value: payload.revision });
    await db.settings.put({ key: SYNCED_AT_KEY, value: now });
  });

  return { status: 'updated', revision: payload.revision };
}

let watchersStarted = false;
let lastAttemptAt = 0;

function requestRefresh() {
  if (Date.now() - lastAttemptAt < MIN_RETRY_MS) return;
  lastAttemptAt = Date.now();
  void syncCommonCatalog();
}

/**
 * Refreshes the common catalog on startup, reconnect and when the app becomes
 * visible again. It never blocks the diary and keeps working offline.
 */
export function startCommonCatalogSync() {
  if (watchersStarted) return;
  watchersStarted = true;
  requestRefresh();
  window.addEventListener('online', requestRefresh);
  window.addEventListener('focus', requestRefresh);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') requestRefresh();
  });
}
