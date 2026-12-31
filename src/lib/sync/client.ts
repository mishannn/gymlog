import { API_URL, SYNC_CONFIGURED } from './config';
import { getAccessToken, refreshAccessToken } from './oauth';
import { t } from '../i18n';
import type { ExerciseSnapshot, FoodSnapshot } from '../types';

export interface SyncSetInput {
  id: string;
  position?: number;
  weight: number;
  reps: number;
  createdAt?: number;
  updatedAt?: number;
}

export interface SyncWorkoutExerciseInput {
  id?: string;
  exerciseId: string;
  position?: number;
  exerciseSnapshot?: ExerciseSnapshot | null;
  sets: SyncSetInput[];
}

export interface SyncWorkoutInput {
  workout: {
    id: string;
    date: string;
    startTime?: string | null;
    endTime?: string | null;
    note?: string | null;
    createdAt?: number;
    updatedAt?: number;
  };
  exercises: SyncWorkoutExerciseInput[];
}

export interface SyncCustomExerciseInput {
  id: string;
  name: string;
  nameRu?: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target?: string;
  muscleGroup?: string;
  secondaryMuscles?: string[];
  instructionStepsRu?: string[];
  mediaUrl?: string;
  attribution?: string;
  isActive?: boolean;
  createdAt?: number;
  updatedAt?: number;
}

export interface SyncFoodItemInput {
  id: string;
  name: string;
  defaultUnit: string;
  calories?: number | null;
  protein?: number | null;
  fat?: number | null;
  carbs?: number | null;
  isActive: boolean;
  createdAt?: number;
  updatedAt?: number;
}

export interface SyncMealItemInput {
  id: string;
  foodItemId: string;
  position?: number;
  amount: number;
  unit: string;
  foodSnapshot?: FoodSnapshot | null;
  createdAt?: number;
  updatedAt?: number;
}

export interface SyncMealInput {
  meal: {
    id: string;
    date: string;
    time?: string | null;
    mealType: string;
    note?: string | null;
    createdAt?: number;
    updatedAt?: number;
  };
  items: SyncMealItemInput[];
}

export interface SyncPayload {
  workouts: SyncWorkoutInput[];
  customExercises?: SyncCustomExerciseInput[];
  foodItems?: SyncFoodItemInput[];
  meals?: SyncMealInput[];
  /** Workouts deleted in this browser: the server sets deletedAt. */
  deletedWorkoutIds?: string[];
  /** Sets deleted in this browser: the server sets deletedAt. */
  deletedSetIds?: string[];
  /** Custom exercises deleted in this browser. */
  deletedExerciseIds?: string[];
  deletedMealIds?: string[];
  deletedMealItemIds?: string[];
}

export interface SyncWorkoutOutput {
  workout: {
    id: string;
    date: string;
    startTime: string | null;
    endTime: string | null;
    note: string | null;
    createdAt: number;
    updatedAt: number;
    deletedAt: number | null;
    source: string;
  };
  exercises: Array<{
    id: string;
    exerciseId: string;
    position: number;
    exercise: unknown;
    exerciseSnapshot?: ExerciseSnapshot | null;
    sets: Array<{
      id: string;
      position: number;
      weight: number;
      reps: number;
      createdAt: number;
      updatedAt: number;
      deletedAt: number | null;
    }>;
  }>;
}

export interface SyncCustomExerciseOutput {
  id: string;
  datasetId?: string;
  source: 'custom';
  name: string;
  nameRu: string;
  aliasRu?: string;
  category: string;
  equipment: string;
  target: string;
  muscleGroup: string;
  secondaryMuscles: string[];
  instructionStepsRu: string[];
  mediaUrl?: string;
  attribution?: string;
  isActive: boolean;
  searchText: string;
  createdAt: number;
  updatedAt: number;
}

export interface SyncFoodItemOutput {
  id: string;
  name: string;
  normalizedName: string;
  defaultUnit: string;
  calories?: number | null;
  protein?: number | null;
  fat?: number | null;
  carbs?: number | null;
  isActive: boolean;
  createdAt: number;
  updatedAt: number;
}

export interface SyncMealOutput {
  meal: {
    id: string;
    date: string;
    time: string | null;
    mealType: string;
    note: string | null;
    createdAt: number;
    updatedAt: number;
    deletedAt: number | null;
    source: string;
  };
  items: Array<{
    id: string;
    foodItemId: string;
    position: number;
    amount: number;
    unit: string;
    foodSnapshot?: FoodSnapshot | null;
    createdAt: number;
    updatedAt: number;
    deletedAt: number | null;
  }>;
}

export interface SyncResponse {
  workouts: SyncWorkoutOutput[];
  customExercises: SyncCustomExerciseOutput[];
  foodItems?: SyncFoodItemOutput[];
  meals?: SyncMealOutput[];
  syncedAt: number;
}

export class SyncNotConfiguredError extends Error {
  constructor() {
    super(t('sync.error.notConfigured'));
    this.name = 'SyncNotConfiguredError';
  }
}

export class SyncHttpError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'SyncHttpError';
    this.status = status;
  }
}

interface RequestOptions {
  retry?: boolean;
  keepalive?: boolean;
}

function delay(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchWithRetry(url: string, init: RequestInit, retry: boolean) {
  const attempts = retry ? 3 : 1;
  let lastError: unknown;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      return await fetch(url, init);
    } catch (error) {
      lastError = error;
      if (attempt < attempts - 1) await delay(500 * 2 ** attempt);
    }
  }
  throw lastError instanceof Error ? lastError : new Error(t('sync.error.network'));
}

async function authorizedFetch(path: string, init: RequestInit, options: RequestOptions = {}) {
  if (!SYNC_CONFIGURED) throw new SyncNotConfiguredError();
  const retry = options.retry !== false;

  const send = (token: string) =>
    fetchWithRetry(
      `${API_URL}${path}`,
      {
        ...init,
        headers: {
          ...(init.headers ?? {}),
          authorization: `Bearer ${token}`,
        },
        keepalive: options.keepalive === true,
        // No cookies: the SPA is a public OAuth client.
        credentials: 'omit',
      },
      retry,
    );

  let token = await getAccessToken();
  let response = await send(token);
  if (response.status === 401) {
    token = await refreshAccessToken();
    response = await send(token);
  }
  return response;
}

async function readJson<T>(response: Response): Promise<T> {
  const payload = (await response.json().catch(() => null)) as
    | (T & { error?: { message?: string; code?: string }; message?: string })
    | null;
  if (!response.ok) {
    const message =
      payload?.error?.message || payload?.message || t('sync.error.serverStatus', { status: response.status });
    throw new SyncHttpError(response.status, message);
  }
  if (!payload) throw new SyncHttpError(response.status, t('sync.error.empty'));
  return payload;
}

export async function pullSync(): Promise<SyncResponse> {
  const response = await authorizedFetch('/api/sync', { method: 'GET' });
  return readJson<SyncResponse>(response);
}

export async function pushSync(
  payload: SyncPayload,
  options: { keepalive?: boolean } = {},
): Promise<SyncResponse | null> {
  const body = JSON.stringify(payload);
  // Browsers cap keepalive bodies at 64 KiB; skip rather than fail loudly.
  if (options.keepalive && body.length > 60_000) return null;
  const response = await authorizedFetch('/api/sync', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body,
  }, { keepalive: options.keepalive });
  return readJson<SyncResponse>(response);
}
