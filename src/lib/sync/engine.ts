import { db } from '../db';
import type { Exercise, Workout, WorkoutExercise, WorkoutSet } from '../types';
import { SYNC_CONFIGURED } from './config';
import {
  AuthError,
  clearAuth,
  getStoredSession,
  type StoredSession,
} from './oauth';
import {
  pullSync,
  pushSync,
  SyncHttpError,
  SyncNotConfiguredError,
  type SyncCustomExerciseInput,
  type SyncPayload,
  type SyncResponse,
  type SyncWorkoutInput,
} from './client';
import { resetSyncStatus, setSyncStatus } from './status';

const LAST_SYNC_KEY = 'sync.lastSyncedAt';
const TOMBSTONES_KEY = 'sync.tombstones';
const OWNER_KEY = 'sync.ownerId';
const DEBOUNCE_MS = 3000;

export interface SyncTombstones {
  workouts: string[];
  sets: string[];
  exercises: string[];
}

interface CollectedChanges {
  payload: SyncPayload;
  sentWorkoutIds: Set<string>;
  sentExerciseIds: Set<string>;
}

let started = false;
let hooksInstalled = false;
let applying = false;
let pushTimer: number | null = null;
let pushInFlight: Promise<void> | null = null;
let pendingPush = false;

const dirtyWorkoutIds = new Set<string>();
const dirtyExerciseIds = new Set<string>();

let tombstoneCache: SyncTombstones | null = null;
let tombstoneLoading: Promise<SyncTombstones> | null = null;

function markWorkoutDirty(workoutId: string) {
  if (applying || !workoutId) return;
  dirtyWorkoutIds.add(workoutId);
  schedulePush();
}

function markExerciseDirty(exerciseId: string) {
  if (applying || !exerciseId) return;
  dirtyExerciseIds.add(exerciseId);
  schedulePush();
}

function installHooks() {
  if (hooksInstalled) return;
  hooksInstalled = true;

  db.workouts.hook('creating', (_primKey, obj) => markWorkoutDirty(obj.id));
  db.workouts.hook('updating', (_mods, primKey) => markWorkoutDirty(String(primKey)));
  db.workouts.hook('deleting', (primKey) => markWorkoutDirty(String(primKey)));

  db.workoutExercises.hook('creating', (_primKey, obj) => markWorkoutDirty(obj.workoutId));
  db.workoutExercises.hook('updating', (_mods, _primKey, obj) => {
    if (!applying) markWorkoutDirty(obj.workoutId);
  });

  db.sets.hook('creating', (_primKey, obj) => markWorkoutDirty(obj.workoutId));
  db.sets.hook('updating', (_mods, _primKey, obj) => {
    if (!applying) markWorkoutDirty(obj.workoutId);
  });

  db.exercises.hook('creating', (_primKey, obj) => {
    if (!applying && obj.source === 'custom') markExerciseDirty(obj.id);
  });
  db.exercises.hook('updating', (_mods, _primKey, obj) => {
    if (!applying && obj.source === 'custom') markExerciseDirty(obj.id);
  });
}

installHooks();

function normalizeTombstones(value: unknown): SyncTombstones {
  const record = (value ?? {}) as Partial<SyncTombstones>;
  return {
    workouts: Array.isArray(record.workouts)
      ? record.workouts.filter((id): id is string => typeof id === 'string')
      : [],
    sets: Array.isArray(record.sets) ? record.sets.filter((id): id is string => typeof id === 'string') : [],
    exercises: Array.isArray(record.exercises)
      ? record.exercises.filter((id): id is string => typeof id === 'string')
      : [],
  };
}

async function readTombstones(): Promise<SyncTombstones> {
  if (tombstoneCache) return tombstoneCache;
  if (!tombstoneLoading) {
    tombstoneLoading = db.settings
      .get(TOMBSTONES_KEY)
      .then((record) => {
        tombstoneCache = normalizeTombstones(record?.value);
        return tombstoneCache;
      })
      .finally(() => {
        tombstoneLoading = null;
      });
  }
  return tombstoneLoading;
}

async function addTombstones(input: {
  workoutIds?: string[];
  setIds?: string[];
  exerciseIds?: string[];
}): Promise<SyncTombstones> {
  const current = await readTombstones();
  const workouts = new Set(current.workouts);
  const sets = new Set(current.sets);
  const exercises = new Set(current.exercises);
  for (const id of input.workoutIds ?? []) workouts.add(id);
  for (const id of input.setIds ?? []) sets.add(id);
  for (const id of input.exerciseIds ?? []) exercises.add(id);
  const next: SyncTombstones = { workouts: [...workouts], sets: [...sets], exercises: [...exercises] };
  tombstoneCache = next;
  await db.settings.put({ key: TOMBSTONES_KEY, value: next });
  return next;
}

/**
 * Local tombstones: the union must not resurrect what was deleted in this
 * browser. Workout and set ids are also sent to the server
 * (`deletedWorkoutIds` / `deletedSetIds`), where they become soft-deleted
 * `deletedAt` rows, so another device cannot push them back. Custom exercise
 * ids are sent as `deletedExerciseIds`.
 */
export async function recordLocalDeletes(input: {
  workoutIds?: string[];
  setIds?: string[];
  exerciseIds?: string[];
}) {
  await addTombstones(input);
  for (const id of input.workoutIds ?? []) markWorkoutDirty(id);
  schedulePush();
}

/**
 * Which account owns the Dexie database. Sync may only push into the account
 * that created (or explicitly adopted) these rows; otherwise the previous
 * user's diary would be uploaded into whoever logs in next on this browser.
 */
async function readOwner(): Promise<string | null> {
  const record = await db.settings.get(OWNER_KEY);
  return typeof record?.value === 'string' && record.value ? record.value : null;
}

async function writeOwner(userId: string) {
  await db.settings.put({ key: OWNER_KEY, value: userId });
}


async function readLastSyncedAt() {
  const record = await db.settings.get(LAST_SYNC_KEY);
  return typeof record?.value === 'number' && Number.isFinite(record.value) ? record.value : 0;
}

async function writeLastSyncedAt(value: number) {
  await db.settings.put({ key: LAST_SYNC_KEY, value });
}

function customExerciseInput(exercise: Exercise): SyncCustomExerciseInput {
  return {
    id: exercise.id,
    name: exercise.name,
    nameRu: exercise.nameRu,
    aliasRu: exercise.aliasRu,
    category: exercise.category,
    equipment: exercise.equipment,
    target: exercise.target,
    muscleGroup: exercise.muscleGroup,
    secondaryMuscles: exercise.secondaryMuscles,
    instructionStepsRu: exercise.instructionStepsRu,
    mediaUrl: exercise.gifPath ?? exercise.imagePath,
    attribution: exercise.attribution,
    isActive: exercise.isActive,
    createdAt: exercise.createdAt,
    updatedAt: exercise.updatedAt,
  };
}

async function collectChanges(initial: boolean, lastSyncedAt: number): Promise<CollectedChanges> {
  const [workouts, entries, sets, exercises] = await Promise.all([
    db.workouts.toArray(),
    db.workoutExercises.toArray(),
    db.sets.toArray(),
    db.exercises.where('source').equals('custom').toArray(),
  ]);

  const latestByWorkout = new Map<string, number>();
  const touch = (workoutId: string, updatedAt: number) => {
    latestByWorkout.set(workoutId, Math.max(latestByWorkout.get(workoutId) ?? 0, updatedAt));
  };
  for (const workout of workouts) touch(workout.id, workout.updatedAt);
  for (const entry of entries) touch(entry.workoutId, entry.updatedAt);
  for (const set of sets) touch(set.workoutId, set.updatedAt);

  const sentWorkoutIds = new Set<string>();
  for (const workout of workouts) {
    const changed =
      initial ||
      dirtyWorkoutIds.has(workout.id) ||
      workout.updatedAt >= lastSyncedAt ||
      (latestByWorkout.get(workout.id) ?? 0) >= lastSyncedAt;
    if (changed) sentWorkoutIds.add(workout.id);
  }

  const sentExerciseIds = new Set<string>();
  for (const exercise of exercises) {
    const changed =
      initial || dirtyExerciseIds.has(exercise.id) || exercise.updatedAt >= lastSyncedAt;
    if (changed) sentExerciseIds.add(exercise.id);
  }

  const tombstones = await readTombstones();
  const localExerciseIds = new Set(exercises.map((exercise) => exercise.id));
  const localWorkoutIds = new Set(workouts.map((workout) => workout.id));
  const localSetIds = new Set(sets.map((set) => set.id));
  const payload: SyncPayload = {
    workouts: buildWorkoutInputs(workouts, entries, sets, sentWorkoutIds),
    customExercises: exercises
      .filter((exercise) => sentExerciseIds.has(exercise.id))
      .map(customExerciseInput),
    // An id that exists locally again (restored or re-created) is not deleted.
    deletedWorkoutIds: tombstones.workouts.filter((id) => !localWorkoutIds.has(id)),
    deletedSetIds: tombstones.sets.filter((id) => !localSetIds.has(id)),
    deletedExerciseIds: tombstones.exercises.filter((id) => !localExerciseIds.has(id)),
  };
  return { payload, sentWorkoutIds, sentExerciseIds };
}

function buildWorkoutInputs(
  workouts: Workout[],
  entries: WorkoutExercise[],
  sets: WorkoutSet[],
  selected: Set<string>,
): SyncWorkoutInput[] {
  if (!selected.size) return [];

  const entriesByWorkout = new Map<string, Map<string, WorkoutExercise>>();
  for (const entry of entries) {
    if (!selected.has(entry.workoutId)) continue;
    const byExercise = entriesByWorkout.get(entry.workoutId) ?? new Map<string, WorkoutExercise>();
    // The server rejects duplicate exercise ids in one bundle.
    if (!byExercise.has(entry.exerciseId)) byExercise.set(entry.exerciseId, entry);
    entriesByWorkout.set(entry.workoutId, byExercise);
  }

  const setsByWorkoutExercise = new Map<string, WorkoutSet[]>();
  for (const set of sets) {
    if (!selected.has(set.workoutId)) continue;
    const key = `${set.workoutId}\u0000${set.exerciseId}`;
    const list = setsByWorkoutExercise.get(key) ?? [];
    list.push(set);
    setsByWorkoutExercise.set(key, list);
  }

  const result: SyncWorkoutInput[] = [];
  for (const workout of workouts) {
    if (!selected.has(workout.id)) continue;
    const byExercise = entriesByWorkout.get(workout.id) ?? new Map();
    const input: SyncWorkoutInput = {
      workout: {
        id: workout.id,
        date: workout.date,
        startTime: workout.startTime ?? null,
        endTime: workout.endTime ?? null,
        note: workout.note ?? null,
        createdAt: workout.createdAt,
        updatedAt: workout.updatedAt,
      },
      exercises: [...byExercise.values()]
        .sort((a, b) => a.position - b.position)
        .map((entry) => ({
          id: entry.id,
          exerciseId: entry.exerciseId,
          position: entry.position,
          sets: (setsByWorkoutExercise.get(`${workout.id}\u0000${entry.exerciseId}`) ?? [])
            .sort((a, b) => a.position - b.position)
            .map((set) => ({
              id: set.id,
              position: set.position,
              weight: set.weight,
              reps: set.reps,
              createdAt: set.createdAt,
              updatedAt: set.updatedAt,
            })),
        })),
    };
    result.push(input);
  }
  return result;
}

async function hasLocalChangesSince(workoutId: string, since: number) {
  const workout = await db.workouts.get(workoutId);
  if (workout && workout.updatedAt >= since) return true;
  const entry = await db.workoutExercises
    .where('workoutId')
    .equals(workoutId)
    .filter((item) => item.updatedAt >= since)
    .first();
  if (entry) return true;
  const set = await db.sets
    .where('workoutId')
    .equals(workoutId)
    .filter((item) => item.updatedAt >= since)
    .first();
  return Boolean(set);
}

async function applyUnion(response: SyncResponse, requestStart: number) {
  const tombstones = await readTombstones();
  const deletedWorkouts = new Set(tombstones.workouts);
  const deletedSets = new Set(tombstones.sets);
  const deletedExercises = new Set(tombstones.exercises);

  applying = true;
  try {
    for (const remote of response.workouts) {
      const id = remote.workout.id;
      // Local tombstones win over the server union.
      if (deletedWorkouts.has(id)) continue;

      if (remote.workout.deletedAt) {
        await db.transaction('rw', [db.workouts, db.workoutExercises, db.sets], async () => {
          if (await hasLocalChangesSince(id, requestStart)) return;
          await db.sets.where('workoutId').equals(id).delete();
          await db.workoutExercises.where('workoutId').equals(id).delete();
          await db.workouts.delete(id);
        });
        continue;
      }

      await db.transaction('rw', [db.workouts, db.workoutExercises, db.sets], async () => {
        if (await hasLocalChangesSince(id, requestStart)) return;

        await db.workouts.put({
          id,
          date: remote.workout.date,
          startTime: remote.workout.startTime ?? undefined,
          endTime: remote.workout.endTime ?? undefined,
          note: remote.workout.note ?? undefined,
          createdAt: remote.workout.createdAt,
          updatedAt: remote.workout.updatedAt,
        });

        await db.workoutExercises.where('workoutId').equals(id).delete();
        const entries = remote.exercises.map((entry) => ({
          id: entry.id,
          workoutId: id,
          exerciseId: entry.exerciseId,
          position: entry.position,
          createdAt: remote.workout.createdAt,
          updatedAt: remote.workout.updatedAt,
        }));
        if (entries.length) await db.workoutExercises.bulkPut(entries);

        await db.sets.where('workoutId').equals(id).delete();
        const incomingSets = remote.exercises.flatMap((entry) =>
          entry.sets
            .filter((set) => !set.deletedAt && !deletedSets.has(set.id))
            .map((set) => ({
              id: set.id,
              workoutId: id,
              exerciseId: entry.exerciseId,
              position: set.position,
              weight: set.weight,
              reps: set.reps,
              createdAt: set.createdAt,
              updatedAt: set.updatedAt,
            })),
        );
        if (incomingSets.length) await db.sets.bulkPut(incomingSets);
      });
    }

    for (const remote of response.customExercises) {
      // Deleted in this browser: the union must not bring it back.
      if (deletedExercises.has(remote.id)) continue;
      const local = await db.exercises.get(remote.id);
      if (local && local.updatedAt >= requestStart) continue;
      await db.exercises.put({
        id: remote.id,
        datasetId: remote.datasetId,
        source: 'custom',
        name: remote.name,
        nameRu: remote.nameRu,
        aliasRu: remote.aliasRu,
        category: remote.category,
        equipment: remote.equipment,
        target: remote.target,
        muscleGroup: remote.muscleGroup,
        secondaryMuscles: remote.secondaryMuscles ?? [],
        instructionStepsRu: remote.instructionStepsRu ?? [],
        gifPath: remote.mediaUrl,
        attribution: remote.attribution,
        isActive: remote.isActive,
        searchText: remote.searchText || `${remote.name} ${remote.nameRu}`.toLowerCase(),
        createdAt: remote.createdAt,
        updatedAt: remote.updatedAt,
      });
    }
  } finally {
    applying = false;
  }
}

async function retainDirtyAfterPush(
  sentWorkoutIds: Set<string>,
  sentExerciseIds: Set<string>,
  requestStart: number,
) {
  for (const id of sentWorkoutIds) {
    if (!(await hasLocalChangesSince(id, requestStart))) dirtyWorkoutIds.delete(id);
  }
  for (const id of sentExerciseIds) {
    const local = await db.exercises.get(id);
    if (!local || local.updatedAt < requestStart) dirtyExerciseIds.delete(id);
  }
}

function statusFromSession(session: StoredSession) {
  setSyncStatus({ user: session.user, error: undefined });
}

async function doPush() {
  if (!SYNC_CONFIGURED) {
    setSyncStatus({
      status: 'signed-out',
      configured: false,
      error: 'Синхронизация не настроена: не задан адрес сервера.',
      user: undefined,
    });
    return;
  }

  const session = await getStoredSession();
  if (!session) {
    resetSyncStatus();
    return;
  }

  statusFromSession(session);
  const owner = await readOwner();
  if (owner && session.user.id && owner !== session.user.id) {
    setSyncStatus({
      status: 'conflict',
      error: 'В этом браузере остались данные другого аккаунта — они не будут загружены.',
      user: session.user,
    });
    return;
  }
  if (!navigator.onLine) {
    setSyncStatus({ status: 'offline', error: undefined });
    return;
  }

  setSyncStatus({ status: 'syncing', error: undefined });
  try {
    const lastSyncedAt = await readLastSyncedAt();
    const initial = lastSyncedAt === 0;
    const requestStart = Date.now();
    const changes = await collectChanges(initial, lastSyncedAt);
    const hasChanges =
      changes.payload.workouts.length > 0 ||
      (changes.payload.customExercises?.length ?? 0) > 0 ||
      (changes.payload.deletedWorkoutIds?.length ?? 0) > 0 ||
      (changes.payload.deletedSetIds?.length ?? 0) > 0 ||
      (changes.payload.deletedExerciseIds?.length ?? 0) > 0;

    const response = hasChanges
      ? await pushSync(changes.payload)
      : await pullSync();

    // The user may have signed out while the request was in flight.
    if (!(await getStoredSession())) {
      resetSyncStatus();
      return;
    }

    if (response) await applyUnion(response, requestStart);
    // The request start is the watermark: anything edited after it stays dirty
    // for the next push, even if it happened while the response was in flight.
    await writeLastSyncedAt(requestStart);
    // Only a successful round-trip proves the local rows belong to this
    // account; a rejected push must not lock the next login out of them.
    if (session.user.id) await writeOwner(session.user.id);
    await retainDirtyAfterPush(changes.sentWorkoutIds, changes.sentExerciseIds, requestStart);

    setSyncStatus({
      status: 'synced',
      lastSyncAt: Date.now(),
      error: undefined,
      user: session.user,
    });
  } catch (error) {
    if (error instanceof SyncNotConfiguredError) {
      setSyncStatus({ status: 'signed-out', configured: false, error: error.message });
      return;
    }
    if (error instanceof AuthError) {
      if (error.offline) {
        setSyncStatus({ status: 'offline', error: error.message });
      } else {
        resetSyncStatus();
        setSyncStatus({ status: 'signed-out', error: error.message });
      }
      return;
    }
    if (error instanceof SyncHttpError) {
      if (error.status === 409) {
        // The local diary contains a workout id owned by another account.
        setSyncStatus({ status: 'conflict', error: error.message, user: session.user });
        return;
      }
      if (error.status === 401 || error.status === 403) {
        await clearAuth();
        setSyncStatus({ status: 'signed-out', user: undefined, error: error.message });
      } else {
        setSyncStatus({ status: 'error', error: error.message });
      }
      return;
    }
    if (!navigator.onLine) {
      setSyncStatus({ status: 'offline', error: 'Нет сети — данные сохранены локально.' });
      return;
    }
    setSyncStatus({
      status: 'error',
      error: error instanceof Error ? error.message : 'Не удалось синхронизировать данные.',
    });
  }
}

function requestPush() {
  if (pushInFlight) {
    pendingPush = true;
    return pushInFlight;
  }
  pushInFlight = doPush().finally(() => {
    pushInFlight = null;
    if (pendingPush) {
      pendingPush = false;
      schedulePush(0);
    }
  });
  return pushInFlight;
}

export function schedulePush(delay = DEBOUNCE_MS) {
  if (!started) return;
  if (pushTimer !== null) window.clearTimeout(pushTimer);
  pushTimer = window.setTimeout(() => {
    pushTimer = null;
    void requestPush();
  }, delay);
}

export function syncNow() {
  if (pushTimer !== null) {
    window.clearTimeout(pushTimer);
    pushTimer = null;
  }
  if (!started) startSyncEngine();
  return requestPush();
}

/**
 * Throw away the local diary and take the server state instead. The server
 * response is fetched first, so an offline failure leaves local data intact.
 */
export async function discardLocalSyncedData() {
  const session = await getStoredSession();
  if (!session?.user.id) throw new Error('Нет активной сессии.');
  if (pushInFlight) await pushInFlight.catch(() => undefined);
  const response = await pullSync();
  const requestStart = Date.now();
  await db.transaction(
    'rw',
    [db.workouts, db.workoutExercises, db.sets, db.exercises],
    async () => {
      await db.sets.clear();
      await db.workoutExercises.clear();
      await db.workouts.clear();
      await db.exercises.where('source').equals('custom').delete();
    },
  );
  tombstoneCache = { workouts: [], sets: [], exercises: [] };
  await db.settings.put({ key: TOMBSTONES_KEY, value: tombstoneCache });
  await db.settings.delete(LAST_SYNC_KEY);
  dirtyWorkoutIds.clear();
  dirtyExerciseIds.clear();
  await writeOwner(session.user.id);
  await applyUnion(response, requestStart);
  await writeLastSyncedAt(requestStart);
  await requestPush();
}

export async function logoutSync() {
  await clearAuth();
  await db.settings.delete(LAST_SYNC_KEY);
  // The owner marker intentionally stays: it lets the next login detect that
  // the local diary belongs to a different account.
  if (pushTimer !== null) {
    window.clearTimeout(pushTimer);
    pushTimer = null;
  }
  dirtyWorkoutIds.clear();
  dirtyExerciseIds.clear();
  // Tombstones are user data, not auth state: keep them so a later login
  // cannot resurrect workouts deleted while signed in.
  resetSyncStatus();
}

async function initEngine() {
  const session = await getStoredSession();
  const lastSyncedAt = await readLastSyncedAt();
  if (!session) {
    resetSyncStatus();
    return;
  }
  setSyncStatus({
    status: lastSyncedAt ? 'synced' : 'syncing',
    lastSyncAt: lastSyncedAt || undefined,
    user: session.user,
  });
  void requestPush();
}

function handlePageHide() {
  if (!started) return;
  // Best effort only: Dexie reads may not finish while the page is going away.
  void (async () => {
    try {
      const session = await getStoredSession();
      if (!session || !navigator.onLine) return;
      const owner = await readOwner();
      if (owner && session.user.id && owner !== session.user.id) return;
      const lastSyncedAt = await readLastSyncedAt();
      const changes = await collectChanges(lastSyncedAt === 0, lastSyncedAt);
      if (
        !changes.payload.workouts.length &&
        !(changes.payload.customExercises?.length ?? 0) &&
        !(changes.payload.deletedWorkoutIds?.length ?? 0) &&
        !(changes.payload.deletedSetIds?.length ?? 0) &&
        !(changes.payload.deletedExerciseIds?.length ?? 0)
      ) {
        return;
      }
      await pushSync(changes.payload, { keepalive: true });
    } catch {
      // Never block unload on sync.
    }
  })();
}

export function startSyncEngine() {
  if (started) return;
  started = true;

  window.addEventListener('online', () => void requestPush());
  window.addEventListener('focus', () => void requestPush());
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') void requestPush();
  });
  window.addEventListener('pagehide', handlePageHide);

  void initEngine();
}
