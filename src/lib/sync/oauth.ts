import { db } from '../db';
import { getLocale, t } from '../i18n';
import {
  API_URL,
  API_RESOURCE,
  OAUTH_CLIENT_ID,
  OAUTH_SCOPES,
  SYNC_CONFIGURED,
  getRedirectUri,
} from './config';
import type { SyncUser } from './status';

const AUTH_KEY = 'sync.auth';
const VERIFIER_KEY = 'gymlog.oauth.verifier';
const STATE_KEY = 'gymlog.oauth.state';
const RETURN_KEY = 'gymlog.oauth.return';

export interface StoredSession {
  refreshToken: string;
  accessTokenExpiresAt: number;
  user: SyncUser;
}

interface TokenResponse {
  access_token?: string;
  refresh_token?: string;
  expires_in?: number;
  token_type?: string;
  scope?: string;
  error?: string;
  error_description?: string;
  message?: string;
}

export class AuthError extends Error {
  offline: boolean;

  constructor(message = t('sync.error.sessionExpired'), offline = false) {
    super(message);
    this.name = 'AuthError';
    this.offline = offline;
  }
}

/** The access token lives in tab memory only. */
let accessToken: string | null = null;
let accessTokenExpiresAt = 0;
let sessionCache: StoredSession | null | undefined;
let refreshPromise: Promise<string> | null = null;
let authGeneration = 0;

function base64UrlEncode(bytes: Uint8Array) {
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function randomToken(byteLength = 32) {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

async function pkceChallenge(verifier: string) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  return base64UrlEncode(new Uint8Array(digest));
}

function normalizeSession(value: unknown): StoredSession | null {
  if (!value || typeof value !== 'object') return null;
  const record = value as Partial<StoredSession>;
  if (typeof record.refreshToken !== 'string' || !record.refreshToken) return null;
  return {
    refreshToken: record.refreshToken,
    accessTokenExpiresAt:
      typeof record.accessTokenExpiresAt === 'number' ? record.accessTokenExpiresAt : 0,
    user: record.user && typeof record.user === 'object' ? record.user : {},
  };
}

function decodeJwtUser(token: string): SyncUser {
  try {
    const [, payload] = token.split('.');
    if (!payload) return {};
    const normalized = payload.replace(/-/g, '+').replace(/_/g, '/');
    const padded = normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=');
    const binary = atob(padded);
    const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
    const claims = JSON.parse(new TextDecoder().decode(bytes)) as {
      sub?: string;
      email?: string;
      name?: string;
    };
    return { id: claims.sub, email: claims.email, name: claims.name };
  } catch {
    return {};
  }
}

function applyAccessToken(token: string, expiresInSeconds: number | undefined) {
  accessToken = token;
  const ttl = typeof expiresInSeconds === 'number' && expiresInSeconds > 0 ? expiresInSeconds : 3600;
  accessTokenExpiresAt = Date.now() + ttl * 1000;
}

async function readStoredSession() {
  if (sessionCache !== undefined) return sessionCache;
  const record = await db.settings.get(AUTH_KEY);
  sessionCache = normalizeSession(record?.value);
  return sessionCache;
}

async function writeSession(session: StoredSession) {
  sessionCache = session;
  await db.settings.put({ key: AUTH_KEY, value: session });
}

async function dropSession() {
  authGeneration += 1;
  accessToken = null;
  accessTokenExpiresAt = 0;
  sessionCache = null;
  await db.settings.delete(AUTH_KEY);
}

export async function getStoredSession() {
  return readStoredSession();
}

export async function hasStoredSession() {
  return Boolean(await readStoredSession());
}

export function beginLogin(returnTo = '/settings') {
  if (!SYNC_CONFIGURED) {
    throw new Error(t('sync.error.notConfiguredAddress'));
  }
  const verifier = randomToken(64);
  const state = randomToken(24);
  sessionStorage.setItem(VERIFIER_KEY, verifier);
  sessionStorage.setItem(STATE_KEY, state);
  sessionStorage.setItem(RETURN_KEY, returnTo.startsWith('/') ? returnTo : '/settings');

  void pkceChallenge(verifier).then((challenge) => {
    const url = new URL(`${API_URL}/api/auth/oauth2/authorize`);
    url.searchParams.set('client_id', OAUTH_CLIENT_ID);
    url.searchParams.set('redirect_uri', getRedirectUri());
    url.searchParams.set('response_type', 'code');
    url.searchParams.set('scope', OAUTH_SCOPES);
    url.searchParams.set('state', state);
    url.searchParams.set('code_challenge', challenge);
    url.searchParams.set('code_challenge_method', 'S256');
    // Better Auth issues an opaque token unless the request names a resource.
    url.searchParams.set('resource', API_RESOURCE);
    // The Worker's SSR pages (sign-in, register, consent) use this hint before
    // falling back to the persisted cookie and Accept-Language.
    url.searchParams.set('lang', getLocale());
    window.location.assign(url.toString());
  });
}

async function exchangeCode(code: string, codeVerifier: string) {
  const response = await fetch(`${API_URL}/api/auth/spa/exchange`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      code,
      code_verifier: codeVerifier,
      client_id: OAUTH_CLIENT_ID,
      redirect_uri: getRedirectUri(),
    }),
  });
  const payload = (await response.json().catch(() => ({}))) as TokenResponse;
  if (!response.ok || !payload.access_token) {
    throw new AuthError(
      payload.error_description || payload.message || t('sync.error.exchangeFailed'),
    );
  }
  return payload;
}

export async function completeLogin(code: string, state: string) {
  const expectedState = sessionStorage.getItem(STATE_KEY);
  const verifier = sessionStorage.getItem(VERIFIER_KEY);
  const returnTo = sessionStorage.getItem(RETURN_KEY) || '/settings';
  sessionStorage.removeItem(STATE_KEY);
  sessionStorage.removeItem(VERIFIER_KEY);
  sessionStorage.removeItem(RETURN_KEY);

  if (!SYNC_CONFIGURED) throw new AuthError(t('sync.error.notConfigured'));
  if (!expectedState || state !== expectedState) {
    throw new AuthError(t('sync.error.stateMismatch'));
  }
  if (!verifier) throw new AuthError(t('sync.error.pkceMissing'));

  const payload = await exchangeCode(code, verifier);
  const token = payload.access_token;
  if (!token) throw new AuthError(t('sync.error.noAccessToken'));
  if (!payload.refresh_token) throw new AuthError(t('sync.error.noRefreshToken'));

  applyAccessToken(token, payload.expires_in);
  const user = decodeJwtUser(token);
  await writeSession({
    refreshToken: payload.refresh_token,
    accessTokenExpiresAt,
    user,
  });
  return { returnTo: returnTo.startsWith('/') ? returnTo : '/settings', user };
}

async function doRefresh(): Promise<string> {
  const session = await readStoredSession();
  if (!session) throw new AuthError();
  const generation = authGeneration;

  let response: Response;
  try {
    response = await fetch(`${API_URL}/api/auth/spa/refresh`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        refresh_token: session.refreshToken,
        client_id: OAUTH_CLIENT_ID,
      }),
    });
  } catch {
    throw new AuthError(t('sync.error.network'), true);
  }

  const payload = (await response.json().catch(() => ({}))) as TokenResponse;
  if (!response.ok || !payload.access_token) {
    if (response.status >= 400 && response.status < 500) {
      // Missing route (404), revoked or expired refresh token: signed-out.
      await dropSession();
      throw new AuthError();
    }
    throw new Error(t('sync.error.refreshFailed'));
  }
  if (generation !== authGeneration) throw new AuthError();

  applyAccessToken(payload.access_token, payload.expires_in);
  const user = { ...session.user, ...decodeJwtUser(payload.access_token) };
  await writeSession({
    refreshToken: payload.refresh_token || session.refreshToken,
    accessTokenExpiresAt,
    user,
  });
  return payload.access_token;
}

export function refreshAccessToken() {
  refreshPromise ??= doRefresh().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

export async function getAccessToken() {
  if (accessToken && accessTokenExpiresAt - 30_000 > Date.now()) return accessToken;
  return refreshAccessToken();
}

export async function clearAuth() {
  await dropSession();
}
