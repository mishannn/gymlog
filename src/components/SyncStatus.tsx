import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { startSyncEngine } from '../lib/sync/engine';
import { syncStatusLabel, useSyncStatus } from '../lib/sync/status';
import { cn } from '../lib/utils';
import { useI18n } from '../lib/i18n';

const DOT_CLASSES: Record<string, string> = {
  'signed-out': 'bg-line-strong',
  syncing: 'bg-warn animate-pulse',
  synced: 'bg-brand',
  offline: 'bg-quiet',
  error: 'bg-danger',
  conflict: 'bg-danger',
};

export function SyncStatus({ compact = false }: { compact?: boolean }) {
  const status = useSyncStatus();
  const { t } = useI18n();

  useEffect(() => {
    startSyncEngine();
  }, []);

  if (!status.configured) {
    return (
      <span
        className={cn(
          'flex items-center gap-2 text-quiet',
          compact ? 'text-xs' : 'text-sm',
        )}
        title={t('sync.notConfiguredTitle')}
      >
        <span className="h-2 w-2 shrink-0 rounded-full bg-line-strong" />
        <span className={cn(compact && 'hidden sm:inline')}>{t('sync.notConfiguredTitle')}</span>
      </span>
    );
  }

  return (
    <Link
      to="/settings"
      title={status.error ?? t('sync.openSettings')}
      className={cn(
        'flex items-center gap-2 rounded-lg text-quiet transition-colors hover:bg-ink/5 hover:text-ink',
        compact ? 'px-2 py-1.5 text-xs' : 'px-3 py-2 text-sm',
      )}
    >
      <span className={cn('h-2 w-2 shrink-0 rounded-full', DOT_CLASSES[status.status])} />
      <span className={cn('truncate', compact && 'hidden sm:inline')}>
        {syncStatusLabel(status.status)}
      </span>
    </Link>
  );
}
