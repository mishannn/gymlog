import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ChevronRight,
  Cloud,
  Download,
  Info,
  Languages,
  LogIn,
  LogOut,
  Palette,
  RefreshCw,
  RotateCcw,
  Server,
  Sparkles,
  Upload,
  UserRound,
  Utensils,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { Input } from '@/components/ui/input';
import { ThemeToggle } from '@/components/ThemeToggle';
import { LanguageToggle } from '@/components/LanguageToggle';
import {
  useAllExercisesIncludingHidden,
  useFoodItems,
  useMealCount,
  useWorkoutCount,
} from '../lib/queries';
import { generateDemoData } from '../lib/demo';
import { clearAllData } from '../lib/db';
import { downloadCsvFile } from '../lib/csv';
import { exportMealsCsv, exportWorkoutsCsv } from '../lib/transfer';
import { formatDate } from '../lib/utils';
import { beginLogin } from '../lib/sync/oauth';
import { discardLocalSyncedData, logoutSync, syncNow } from '../lib/sync/engine';
import { syncStatusLabel, useSyncStatus } from '../lib/sync/status';
import { API_URL, BUILD_API_URL, hasStoredApiUrl } from '../lib/sync/config';
import { applyServerUrl } from '../lib/sync/server';
import { useI18n } from '../lib/i18n';

const SYNC_DOT: Record<string, string> = {
  'signed-out': 'bg-line-strong',
  conflict: 'bg-danger',
  syncing: 'bg-warn animate-pulse',
  synced: 'bg-brand',
  offline: 'bg-quiet',
  error: 'bg-danger',
};

export function SettingsPage() {
  const { t, locale } = useI18n();
  const exercises = useAllExercisesIncludingHidden();
  const workoutCount = useWorkoutCount();
  const foodItems = useFoodItems(true);
  const mealCount = useMealCount();
  const sync = useSyncStatus();
  const [demoOpen, setDemoOpen] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportingMeals, setExportingMeals] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const [conflictBusy, setConflictBusy] = useState(false);
  const [serverDraft, setServerDraft] = useState(API_URL);
  const [serverError, setServerError] = useState('');
  const [serverBusy, setServerBusy] = useState(false);
  const [serverHasOverride, setServerHasOverride] = useState(hasStoredApiUrl);

  const tag = locale === 'ru' ? 'ru-RU' : 'en-US';
  const customCount = exercises?.filter((exercise) => exercise.source === 'custom').length ?? 0;
  const totalCount = exercises?.length ?? 0;
  const foodCount = foodItems?.filter((item) => item.isActive).length ?? 0;
  const signedIn = sync.status !== 'signed-out';
  const syncing = sync.status === 'syncing';

  const handleLogin = () => {
    try {
      setAuthBusy(true);
      beginLogin('/settings');
    } catch (error) {
      setAuthBusy(false);
      toast.error(error instanceof Error ? error.message : t('settings.loginError'));
    }
  };

  const handleLogout = async () => {
    setAuthBusy(true);
    try {
      await logoutSync();
      toast.success(t('settings.logoutDone'));
    } finally {
      setAuthBusy(false);
    }
  };

  const persistServerUrl = async (value: string, message: string) => {
    if (serverBusy) return;
    setServerBusy(true);
    setServerError('');
    try {
      const result = await applyServerUrl(value);
      setServerDraft(result.address);
      setServerHasOverride(hasStoredApiUrl());
      if (result.changed) {
        toast.success(`${message} ${t('settings.reloading')}`);
        window.location.reload();
        return;
      }
      toast.success(message);
    } catch (error) {
      setServerError(error instanceof Error ? error.message : t('settings.serverSaveError'));
    } finally {
      setServerBusy(false);
    }
  };

  const handleServerSave = () => void persistServerUrl(serverDraft, t('settings.serverSaved'));
  const handleServerReset = () =>
    void persistServerUrl('', t('settings.serverReset'));

  const lastSyncLabel = sync.lastSyncAt
    ? `${formatDate(sync.lastSyncAt, 'short')}, ${new Date(sync.lastSyncAt).toLocaleTimeString(
        tag,
        { hour: '2-digit', minute: '2-digit' },
      )}`
    : t('settings.never');

  const handleDiscard = async () => {
    setConflictBusy(true);
    try {
      await discardLocalSyncedData();
      toast.success(t('settings.discarded'));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('settings.discardError'));
    } finally {
      setConflictBusy(false);
    }
  };

  const handleExport = async () => {
    if (exporting) return;
    setExporting(true);
    try {
      const result = await exportWorkoutsCsv();
      if (!result.workouts) {
        toast.error(t('settings.exportEmpty'));
        return;
      }
      downloadCsvFile(result.filename, result.content);
      toast.success(t('settings.exported', { count: result.workouts }));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('settings.exportError'));
    } finally {
      setExporting(false);
    }
  };

  const handleExportMeals = async () => {
    if (exportingMeals) return;
    setExportingMeals(true);
    try {
      const result = await exportMealsCsv();
      if (!result.meals) {
        toast.error(t('settings.exportMealsEmpty'));
        return;
      }
      downloadCsvFile(result.filename, result.content);
      toast.success(t('settings.exportedMeals', { count: result.meals }));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('settings.exportError'));
    } finally {
      setExportingMeals(false);
    }
  };

  const runDemo = async () => {
    setDemoOpen(false);
    setBusy(true);
    try {
      const added = await generateDemoData();
      toast.success(t('settings.demoAdded', { count: added }));
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('settings.demoError'));
    } finally {
      setBusy(false);
    }
  };

  const handleDemoClick = () => {
    if (workoutCount && workoutCount > 0) setDemoOpen(true);
    else void runDemo();
  };

  const runReset = async () => {
    setResetOpen(false);
    await clearAllData();
    window.location.reload();
  };

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">{t('settings.title')}</h1>
      </header>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Palette size={15} className="text-brand" />
          {t('theme.section')}
        </div>
        <p className="mt-0.5 text-xs leading-relaxed text-quiet">{t('theme.description')}</p>
        <div className="mt-3">
          <ThemeToggle />
        </div>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Languages size={15} className="text-brand" />
          {t('language.section')}
        </div>
        <p className="mt-0.5 text-xs leading-relaxed text-quiet">{t('language.description')}</p>
        <div className="mt-3">
          <LanguageToggle />
        </div>
      </section>

      <section className="divide-y divide-line rounded-2xl border border-line bg-panel">
        <Link
          to="/manage"
          className="flex items-center justify-between gap-3 px-4 py-3.5 transition-colors hover:bg-ink/[0.03]"
        >
          <div>
            <p className="text-sm font-semibold">{t('settings.exercises')}</p>
            <p className="mt-0.5 text-xs text-quiet tnum">
              {t('settings.catalogCount', {
                count: totalCount.toLocaleString(tag),
                custom: customCount,
              })}
            </p>
          </div>
          <span className="flex items-center gap-1 text-xs font-medium text-quiet">
            {t('settings.manage')}
            <ChevronRight size={16} />
          </span>
        </Link>
        <Link
          to="/foods"
          className="flex items-center justify-between gap-3 px-4 py-3.5 transition-colors hover:bg-ink/[0.03]"
        >
          <div className="flex min-w-0 items-center gap-2.5">
            <Utensils size={15} className="shrink-0 text-brand" />
            <div className="min-w-0">
              <p className="text-sm font-semibold">{t('settings.foods')}</p>
              <p className="mt-0.5 text-xs text-quiet tnum">
                {t('settings.foodsCount', {
                  count: foodCount,
                  meals: mealCount ?? 0,
                })}
              </p>
            </div>
          </div>
          <span className="flex shrink-0 items-center gap-1 text-xs font-medium text-quiet">
            {t('settings.manage')}
            <ChevronRight size={16} />
          </span>
        </Link>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Cloud size={15} className="text-brand" />
            {t('sync.title')}
          </div>
          {sync.configured && (
            <span className="flex items-center gap-1.5 text-xs font-medium text-quiet">
              <span className={`h-2 w-2 rounded-full ${SYNC_DOT[sync.status]}`} />
              {syncStatusLabel(sync.status)}
            </span>
          )}
        </div>

        <div className="mt-3 rounded-xl border border-line bg-panel-2 p-3">
          <label
            htmlFor="sync-server-url"
            className="flex items-center gap-1.5 text-xs font-semibold"
          >
            <Server size={13} className="text-brand" />
            {t('sync.serverAddress')}
          </label>
          <p className="mt-0.5 text-[11px] leading-relaxed text-quiet">
            {t('sync.serverDescription')}
          </p>
          <div className="mt-2 grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto]">
            <Input
              id="sync-server-url"
              value={serverDraft}
              onChange={(event) => {
                setServerDraft(event.target.value);
                if (serverError) setServerError('');
              }}
              placeholder="https://api.example.com"
              inputMode="url"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              aria-invalid={Boolean(serverError)}
              className="bg-panel"
              disabled={serverBusy}
            />
            <Button size="sm" className="sm:h-9" onClick={handleServerSave} disabled={serverBusy}>
              {t('sync.save')}
            </Button>
          </div>
          {serverError && (
            <p className="mt-2 flex items-start gap-1.5 text-[11px] leading-relaxed text-danger">
              <AlertTriangle size={13} className="mt-0.5 shrink-0" />
              {serverError}
            </p>
          )}
          <div className="mt-2 flex items-start justify-between gap-2">
            <p className="text-[11px] leading-relaxed text-quiet">{t('sync.serverSavedHint')}</p>
            {serverHasOverride && (
              <Button
                variant="ghost"
                size="xs"
                className="shrink-0"
                onClick={handleServerReset}
                disabled={serverBusy}
              >
                {t('sync.reset')}
              </Button>
            )}
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-quiet tnum">
            {BUILD_API_URL
              ? t('sync.defaultFromBuild', { url: BUILD_API_URL })
              : t('sync.noDefault')}
          </p>
        </div>

        {!sync.configured ? (
          <p className="mt-2 text-xs leading-relaxed text-quiet">{t('sync.notConfigured')}</p>
        ) : !signedIn ? (
          <>
            <p className="mt-2 text-xs leading-relaxed text-quiet">
              {t('sync.signInDescription')}
            </p>
            {sync.error && (
              <p className="mt-2 flex items-start gap-1.5 text-xs leading-relaxed text-danger">
                <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                {sync.error}
              </p>
            )}
            <Button className="mt-3 w-full" onClick={handleLogin} disabled={authBusy}>
              <LogIn size={15} />
              {t('sync.signIn')}
            </Button>
          </>
        ) : sync.status === 'conflict' ? (
          <>
            <p className="mt-2 text-xs leading-relaxed text-quiet">
              {t('sync.conflictDescription', {
                suffix: sync.user?.email
                  ? t('sync.conflictSuffix', { email: sync.user.email })
                  : '',
              })}
            </p>
            <p className="mt-2 text-xs leading-relaxed text-quiet">
              {t('sync.conflictCsvHint')}
            </p>
            <div className="mt-3 grid gap-2">
              <Button
                variant="secondary"
                className="w-full"
                onClick={() => void handleDiscard()}
                disabled={conflictBusy}
              >
                <RefreshCw size={15} />
                {t('sync.discard')}
              </Button>
              <Button
                variant="secondary"
                className="w-full"
                onClick={() => void handleLogout()}
                disabled={conflictBusy || authBusy}
              >
                <LogOut size={15} />
                {t('sync.signOut')}
              </Button>
            </div>
          </>
        ) : (
          <>
            <p className="mt-2 text-xs leading-relaxed text-quiet tnum">
              {sync.user?.email
                ? t('sync.lastSyncLine', {
                    email: sync.user.email,
                    time: lastSyncLabel,
                  })
                : t('sync.lastSyncLineNoEmail', { time: lastSyncLabel })}
            </p>
            {sync.error && (
              <p className="mt-2 flex items-start gap-1.5 text-xs leading-relaxed text-danger">
                <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                {sync.error}
              </p>
            )}
            <div className="mt-3 grid grid-cols-2 gap-2">
              <Button
                variant="secondary"
                className="w-full"
                onClick={() => void syncNow()}
                disabled={syncing}
              >
                <RefreshCw size={15} className={syncing ? 'animate-spin' : undefined} />
                {syncing ? t('sync.syncing') : t('sync.syncNow')}
              </Button>
              <Button
                variant="secondary"
                className="w-full"
                onClick={() => void handleLogout()}
                disabled={authBusy}
              >
                <LogOut size={15} />
                {t('sync.signOut')}
              </Button>
            </div>
          </>
        )}
      </section>

      {sync.configured && (
        <section className="rounded-2xl border border-line bg-panel p-4">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <UserRound size={15} className="text-brand" />
            {t('settings.accountTitle')}
          </div>
          <p className="mt-0.5 text-xs leading-relaxed text-quiet">
            {t('settings.accountDescription')}
          </p>
          {signedIn ? (
            sync.user?.email && (
              <p className="mt-2 text-xs leading-relaxed text-quiet">
                {t('settings.accountFor', { email: sync.user.email })}
              </p>
            )
          ) : (
            <p className="mt-2 text-xs leading-relaxed text-quiet">
              {t('settings.accountSignIn')}
            </p>
          )}
          <Button variant="secondary" className="mt-3 w-full" asChild>
            <a
              href={`${API_URL}/account?lang=${locale}`}
              target="_blank"
              rel="noreferrer"
            >
              <UserRound size={15} />
              {signedIn ? t('settings.accountManage') : t('settings.accountOpen')}
            </a>
          </Button>
        </section>
      )}

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Download size={15} className="text-brand" />
          {t('settings.data')}
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2">
          <Button
            variant="secondary"
            className="w-full"
            onClick={handleExport}
            disabled={exporting}
          >
            {exporting ? (
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-quiet border-t-transparent" />
            ) : (
              <Download size={15} />
            )}
            {exporting ? t('settings.preparing') : t('settings.downloadCsv')}
          </Button>
          <Button variant="secondary" className="w-full" asChild>
            <Link to="/import">
              <Upload size={15} />
              {t('settings.importCsv')}
            </Link>
          </Button>
          <Button
            variant="secondary"
            className="col-span-2 w-full"
            onClick={() => void handleExportMeals()}
            disabled={exportingMeals}
          >
            {exportingMeals ? (
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-quiet border-t-transparent" />
            ) : (
              <Download size={15} />
            )}
            {exportingMeals ? t('settings.preparing') : t('settings.downloadMealsCsv')}
          </Button>
        </div>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand">
            <Sparkles size={17} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold">{t('settings.demoTitle')}</p>
            <p className="mt-0.5 text-xs leading-relaxed text-quiet">
              {t('settings.demoDescription')}
            </p>
          </div>
        </div>
        <Button
          size="default"
          variant="secondary"
          className="mt-3 w-full"
          onClick={handleDemoClick}
          disabled={busy}
        >
          <Sparkles size={15} />
          {t('settings.addDemo')}
        </Button>

        <div className="mt-4 border-t border-line pt-4">
          <div className="flex items-start gap-3">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-danger/10 text-danger">
              <RotateCcw size={17} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold">{t('settings.resetTitle')}</p>
              <p className="mt-0.5 text-xs leading-relaxed text-quiet">
                {signedIn ? t('settings.resetLocal') : t('settings.resetAll')}
              </p>
            </div>
          </div>
          <Button
            size="default"
            variant="destructive"
            className="mt-3 w-full"
            onClick={() => setResetOpen(true)}
            disabled={busy}
          >
            <RotateCcw size={15} />
            {t('settings.resetButton')}
          </Button>
        </div>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Info size={15} className="text-brand" />
          {t('settings.about')}
        </div>
        <p className="mt-2 text-xs leading-relaxed text-quiet">
          Gymlog 0.1.0 · {t('common.exercises', { count: totalCount })}.
        </p>
        <ul className="mt-3 space-y-2 text-xs leading-relaxed">
          <li>
            <a
              href="https://github.com/mishannn/gymlog"
              target="_blank"
              rel="noreferrer"
              className="font-medium text-brand underline underline-offset-2 hover:text-brand-strong"
            >
              GitHub
            </a>{' '}
            <span className="text-quiet">{t('settings.githubNote')}</span>
          </li>
          <li>
            <a
              href="https://github.com/hasaneyldrm/exercises-dataset"
              target="_blank"
              rel="noreferrer"
              className="font-medium text-brand underline underline-offset-2 hover:text-brand-strong"
            >
              exercises-dataset
            </a>{' '}
            <span className="text-quiet">{t('settings.licenseMit')}</span>
          </li>
          <li>
            <a
              href="https://gymvisual.com/"
              target="_blank"
              rel="noreferrer"
              className="font-medium text-brand underline underline-offset-2 hover:text-brand-strong"
            >
              Gym visual
            </a>{' '}
            <span className="text-quiet">{t('settings.media')}</span>
          </li>
        </ul>
      </section>

      <ConfirmDialog
        open={demoOpen}
        onClose={() => setDemoOpen(false)}
        title={t('settings.demoConfirmTitle')}
        description={t('settings.demoConfirmDescription')}
        confirmLabel={t('settings.add')}
        onConfirm={runDemo}
      />

      <ConfirmDialog
        open={resetOpen}
        onClose={() => setResetOpen(false)}
        title={t('settings.resetConfirmTitle')}
        description={t('settings.resetConfirmDescription')}
        confirmLabel={t('settings.erase')}
        confirmVariant="danger"
        onConfirm={runReset}
      />
    </div>
  );
}
