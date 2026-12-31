import { db } from '../db';
import { API_URL, BUILD_API_URL, normalizeApiUrl, saveApiUrl } from './config';
import { resetSyncStatus } from './status';

const OAUTH_SESSION_KEYS = [
  'gymlog.oauth.verifier',
  'gymlog.oauth.state',
  'gymlog.oauth.return',
];

export interface ServerUrlChangeResult {
  /** Effective address the app will use after reload. */
  address: string;
  /** Whether the address changed from the current one (sync session was reset). */
  changed: boolean;
}

/**
 * Saves the server address. If it changes, clears tokens, the sync session,
 * and service markers (owner, last sync, tombstones) so data from one server
 * does not leak into another. Local workouts in Dexie stay untouched.
 */
export async function applyServerUrl(input: string): Promise<ServerUrlChangeResult> {
  const normalized = normalizeApiUrl(input);
  const address = normalized || BUILD_API_URL;
  const changed = address !== API_URL;

  saveApiUrl(normalized);

  if (changed) {
    await db.settings.where('key').startsWith('sync.').delete();
    await db.settings.where('key').startsWith('catalog.').delete();
    await db.transaction('rw', [db.exercises, db.foodItems], async () => {
      await db.exercises.where('source').equals('dataset').delete();
      await db.foodItems.where('scope').equals('common').delete();
    });
    for (const key of OAUTH_SESSION_KEYS) sessionStorage.removeItem(key);
    resetSyncStatus();
  }

  return { address, changed };
}
