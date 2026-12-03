import { db } from '../db';
import { API_URL, BUILD_API_URL, normalizeApiUrl, saveApiUrl } from './config';
import { resetSyncStatus } from './status';

const OAUTH_SESSION_KEYS = [
  'gymlog.oauth.verifier',
  'gymlog.oauth.state',
  'gymlog.oauth.return',
];

export interface ServerUrlChangeResult {
  /** Фактический адрес, который будет использовать приложение после перезагрузки. */
  address: string;
  /** Изменился ли адрес относительно текущего (тогда сброшена сессия синхронизации). */
  changed: boolean;
}

/**
 * Сохраняет адрес сервера. Если адрес меняется, стирает токены, сессию
 * синхронизации и служебные отметки (владелец, последняя синхронизация,
 * tombstones), чтобы данные одного сервера не ушли на другой.
 * Локальные тренировки в Dexie не трогаются.
 */
export async function applyServerUrl(input: string): Promise<ServerUrlChangeResult> {
  const normalized = normalizeApiUrl(input);
  const address = normalized || BUILD_API_URL;
  const changed = address !== API_URL;

  saveApiUrl(normalized);

  if (changed) {
    await db.settings.where('key').startsWith('sync.').delete();
    for (const key of OAUTH_SESSION_KEYS) sessionStorage.removeItem(key);
    resetSyncStatus();
  }

  return { address, changed };
}
