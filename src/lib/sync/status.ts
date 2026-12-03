import { useSyncExternalStore } from 'react';
import { t } from '../i18n';
import { SYNC_CONFIGURED } from './config';

export type SyncStatusValue = 'signed-out' | 'syncing' | 'synced' | 'offline' | 'error' | 'conflict';

export interface SyncUser {
  id?: string;
  email?: string;
  name?: string;
}

export interface SyncStatusState {
  status: SyncStatusValue;
  /** Time of the last successful sync, ms. */
  lastSyncAt?: number;
  error?: string;
  user?: SyncUser;
  configured: boolean;
}

const initialState: SyncStatusState = {
  status: 'signed-out',
  configured: SYNC_CONFIGURED,
};

let state: SyncStatusState = initialState;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

export function getSyncStatus() {
  return state;
}

export function setSyncStatus(patch: Partial<SyncStatusState>) {
  const next = { ...state, ...patch };
  if (
    next.status === state.status &&
    next.lastSyncAt === state.lastSyncAt &&
    next.error === state.error &&
    next.user === state.user
  ) {
    return;
  }
  state = next;
  emit();
}

export function resetSyncStatus(user?: SyncUser) {
  state = { ...initialState, user };
  emit();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSyncStatus() {
  return useSyncExternalStore(subscribe, getSyncStatus, getSyncStatus);
}

export function syncStatusLabel(status: SyncStatusValue) {
  switch (status) {
    case 'signed-out':
      return t('sync.status.signed-out');
    case 'syncing':
      return t('sync.status.syncing');
    case 'synced':
      return t('sync.status.synced');
    case 'offline':
      return t('sync.status.offline');
    case 'error':
      return t('sync.status.error');
    case 'conflict':
      return t('sync.status.conflict');
  }
}
