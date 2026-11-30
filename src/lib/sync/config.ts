const rawApiUrl = (import.meta.env.VITE_API_URL as string | undefined)?.trim();

/**
 * Production builds must provide VITE_API_URL explicitly: guessing a host
 * would silently point users at a server that does not own their data.
 * Dev falls back to the local Worker.
 */
export const API_URL = rawApiUrl
  ? rawApiUrl.replace(/\/+$/, '')
  : import.meta.env.PROD
    ? ''
    : 'http://localhost:8787';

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
