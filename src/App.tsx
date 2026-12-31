import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Dumbbell, RefreshCw } from 'lucide-react';
import { ensureSeeded } from './lib/db';
import { startCommonCatalogSync } from './lib/catalog/common';
import { AppShell } from './components/AppShell';
import { Toaster } from '@/components/ui/sonner';
import { Button } from '@/components/ui/button';
import { PageLoading, PageNotFound } from './components/ui/PageState';
import { InteractionFeedback } from './components/InteractionFeedback';
import { HomePage } from './pages/HomePage';
import { WorkoutPage } from './pages/WorkoutPage';
import { MealPage } from './pages/MealPage';
import { CatalogPage } from './pages/CatalogPage';
import { HistoryPage } from './pages/HistoryPage';
import { CoachPage } from './pages/CoachPage';
import { ManagePage } from './pages/ManagePage';
import { SettingsPage } from './pages/SettingsPage';
import { OAuthCallbackPage } from './pages/OAuthCallbackPage';
import { useI18n } from './lib/i18n';

const ExerciseDetailPage = lazy(() =>
  import('./pages/ExerciseDetailPage').then((module) => ({ default: module.ExerciseDetailPage })),
);

const ImportPage = lazy(() =>
  import('./pages/ImportPage').then((module) => ({ default: module.ImportPage })),
);

const basename = import.meta.env.BASE_URL.replace(/\/+$/, '') || '/';

function ScrollToTop() {
  const location = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [location.pathname]);
  return null;
}

function Splash() {
  const { t } = useI18n();
  return (
    <div className="grid min-h-dvh place-items-center bg-canvas">
      <div className="flex flex-col items-center gap-4">
        <span className="grid h-14 w-14 place-items-center rounded-2xl bg-brand text-brand-ink">
          <Dumbbell size={27} strokeWidth={2.4} />
        </span>
        <p className="text-sm font-medium text-quiet">{t('app.splash')}</p>
        <div className="h-1 w-40 overflow-hidden rounded-full bg-panel-2">
          <div className="h-full w-1/2 animate-pulse rounded-full bg-brand" />
        </div>
      </div>
    </div>
  );
}

function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  const { t } = useI18n();
  return (
    <div className="grid min-h-dvh place-items-center px-6">
      <div className="max-w-sm text-center">
        <span className="mx-auto grid h-12 w-12 place-items-center rounded-2xl bg-danger/10 text-danger">
          <RefreshCw size={22} />
        </span>
        <h1 className="mt-4 text-lg font-semibold">{t('app.loadErrorTitle')}</h1>
        <p className="mt-1.5 text-sm leading-relaxed text-quiet">{message}</p>
        <Button className="mt-5" onClick={onRetry}>
          {t('app.retry')}
        </Button>
      </div>
    </div>
  );
}

export default function App() {
  const { t } = useI18n();
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [error, setError] = useState('');

  const load = useCallback(() => {
    setStatus('loading');
    ensureSeeded()
      .then(() => {
        startCommonCatalogSync();
        setStatus('ready');
      })
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : t('app.loadErrorUnknown'));
        setStatus('error');
      });
  }, [t]);

  useEffect(() => {
    load();
  }, [load]);

  if (status === 'loading') return <Splash />;
  if (status === 'error') return <LoadError message={error} onRetry={load} />;

  return (
    <>
      <BrowserRouter basename={basename}>
        <ScrollToTop />
        <Routes>
          <Route path="/oauth/callback" element={<OAuthCallbackPage />} />
          <Route element={<AppShell />}>
            <Route path="/" element={<HomePage />} />
            <Route path="/workout/:id" element={<WorkoutPage />} />
            <Route path="/meal/:id" element={<MealPage />} />
            <Route path="/catalog" element={<CatalogPage />} />
            <Route path="/foods" element={<Navigate to="/catalog?tab=food" replace />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/coach" element={<CoachPage />} />
            <Route path="/exercises" element={<Navigate to="/catalog" replace />} />
            <Route
              path="/exercises/:id"
              element={
                <Suspense fallback={<PageLoading />}>
                  <ExerciseDetailPage />
                </Suspense>
              }
            />
            <Route path="/manage" element={<ManagePage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route
              path="/import"
              element={
                <Suspense fallback={<PageLoading />}>
                  <ImportPage />
                </Suspense>
              }
            />
            <Route path="*" element={<PageNotFound message={t('app.notFound')} />} />
          </Route>
        </Routes>
      </BrowserRouter>
      <Toaster position="top-center" offset={68} />
      <InteractionFeedback />
    </>
  );
}
