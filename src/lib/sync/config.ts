const rawApiUrl = (import.meta.env.VITE_API_URL as string | undefined)?.trim();

/**
 * Production builds must provide VITE_API_URL explicitly: guessing a host
 * would silently point users at a server that does not own their data.
 * Dev falls back to the local Worker.
 */
export const BUILD_API_URL = rawApiUrl
  ? rawApiUrl.replace(/\/+$/, '')
  : import.meta.env.PROD
    ? ''
    : 'http://localhost:8787';

/** Адрес, сохранённый в настройках приложения. Перекрывает адрес из сборки. */
export const API_URL_STORAGE_KEY = 'gymlog.sync.apiUrl';

const LOCAL_HTTP_HOSTS = new Set(['localhost', '127.0.0.1']);

/**
 * Приводит адрес сервера к виду без пробелов и хвостовых слэшей.
 * Пустая строка означает «использовать значение из сборки».
 * Бросает Error с понятным текстом для неверного адреса.
 */
export function normalizeApiUrl(input: string): string {
  const value = input.trim();
  if (!value) return '';

  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error('Введите полный адрес, например https://api.example.com.');
  }

  const isLocalHttp = url.protocol === 'http:' && LOCAL_HTTP_HOSTS.has(url.hostname);
  if (url.protocol !== 'https:' && !isLocalHttp) {
    throw new Error(
      'Можно использовать только HTTPS. HTTP разрешён только для localhost и 127.0.0.1.',
    );
  }
  if (url.username || url.password) {
    throw new Error('Адрес не должен содержать логин или пароль.');
  }
  if (url.search || url.hash) {
    throw new Error('Адрес не должен содержать параметры запроса или якорь.');
  }

  const path = url.pathname.replace(/\/+$/, '');
  return `${url.protocol}//${url.host}${path}`;
}

/** Сохранённый пользователем адрес или null, если его нет либо он невалиден. */
export function readStoredApiUrl(): string | null {
  try {
    const raw = localStorage.getItem(API_URL_STORAGE_KEY);
    if (!raw) return null;
    const normalized = normalizeApiUrl(raw);
    return normalized || null;
  } catch {
    return null;
  }
}

export function hasStoredApiUrl() {
  return readStoredApiUrl() !== null;
}

/** Сохраняет адрес; пустая строка удаляет override. */
export function saveApiUrl(input: string) {
  const normalized = normalizeApiUrl(input);
  if (!normalized) {
    localStorage.removeItem(API_URL_STORAGE_KEY);
    return '';
  }
  localStorage.setItem(API_URL_STORAGE_KEY, normalized);
  return normalized;
}

/** Фактический адрес: сохранённый override, иначе значение из сборки. */
export const API_URL = readStoredApiUrl() ?? BUILD_API_URL;

const syncEnabled = (import.meta.env.VITE_SYNC_ENABLED as string | undefined) !== 'false';

export const SYNC_CONFIGURED = syncEnabled && API_URL.length > 0;

export const OAUTH_CLIENT_ID =
  (import.meta.env.VITE_OAUTH_CLIENT_ID as string | undefined)?.trim() || 'gymlog-spa';

export const OAUTH_SCOPES = 'gymlog:read gymlog:write offline_access';

/** `/gymlog/oauth/callback` in production, `/oauth/callback` in dev. */
export const CALLBACK_PATH = `${import.meta.env.BASE_URL.replace(/\/+$/, '')}/oauth/callback`;

export const API_RESOURCE = SYNC_CONFIGURED ? `${API_URL}/api` : '';

export function getRedirectUri() {
  return new URL(CALLBACK_PATH, window.location.origin).toString();
}
