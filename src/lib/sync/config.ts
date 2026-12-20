import { t } from '../i18n';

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

/** Address saved in app settings. Overrides the build-time address. */
export const API_URL_STORAGE_KEY = 'gymlog.sync.apiUrl';

const LOCAL_HTTP_HOSTS = new Set(['localhost', '127.0.0.1']);

/**
 * Normalizes a server address: trims whitespace and trailing slashes.
 * An empty string means "use the build-time value".
 * Throws an Error with a readable message for an invalid address.
 */
export function normalizeApiUrl(input: string): string {
  const value = input.trim();
  if (!value) return '';

  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error(t('sync.server.invalid'));
  }

  const isLocalHttp = url.protocol === 'http:' && LOCAL_HTTP_HOSTS.has(url.hostname);
  if (url.protocol !== 'https:' && !isLocalHttp) {
    throw new Error(t('sync.server.httpsOnly'));
  }
  if (url.username || url.password) {
    throw new Error(t('sync.server.noCredentials'));
  }
  if (url.search || url.hash) {
    throw new Error(t('sync.server.noQuery'));
  }

  const path = url.pathname.replace(/\/+$/, '');
  return `${url.protocol}//${url.host}${path}`;
}

/** User-saved address, or null when it is missing or invalid. */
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

/** Saves the address; an empty string removes the override. */
export function saveApiUrl(input: string) {
  const normalized = normalizeApiUrl(input);
  if (!normalized) {
    localStorage.removeItem(API_URL_STORAGE_KEY);
    return '';
  }
  localStorage.setItem(API_URL_STORAGE_KEY, normalized);
  return normalized;
}

/** Effective address: saved override, otherwise the build-time value. */
export const API_URL = readStoredApiUrl() ?? BUILD_API_URL;

const syncEnabled = (import.meta.env.VITE_SYNC_ENABLED as string | undefined) !== 'false';

export const SYNC_CONFIGURED = syncEnabled && API_URL.length > 0;

export const OAUTH_CLIENT_ID =
  (import.meta.env.VITE_OAUTH_CLIENT_ID as string | undefined)?.trim() || 'gymlog-spa';

export const OAUTH_SCOPES = 'gymlog:read gymlog:write offline_access';

/** OAuth callback path for the current base URL (`/oauth/callback` at the root). */
export const CALLBACK_PATH = `${import.meta.env.BASE_URL.replace(/\/+$/, '')}/oauth/callback`;

export const API_RESOURCE = SYNC_CONFIGURED ? `${API_URL}/api` : '';

export function getRedirectUri() {
  return new URL(CALLBACK_PATH, window.location.origin).toString();
}
