import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CalendarPlus, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { EmptyState } from '../components/ui/EmptyState';
import { WorkoutSummaryCard } from '../components/WorkoutSummaryCard';
import { useWeekStats, useWorkoutSummaries } from '../lib/queries';
import { createWorkout } from '../lib/repo';
import { capitalize, formatDate, formatVolume, todayKey } from '../lib/utils';
import { useI18n } from '../lib/i18n';

export function HomePage() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const week = useWeekStats();
  const summaries = useWorkoutSummaries(3);
  const [date, setDate] = useState(todayKey);
  const [creating, setCreating] = useState(false);

  const handleCreate = async () => {
    if (!date) return;
    setCreating(true);
    try {
      const id = await createWorkout(date);
      navigate(`/workout/${id}`);
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-6">
      <header>
        <p className="text-[13px] font-medium text-quiet">
          {capitalize(formatDate(Date.now(), 'weekday'))}
        </p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t('home.title')}</h1>
      </header>

      <section className="relative overflow-hidden rounded-3xl bg-brand-block p-5 text-brand-block-ink">
        <div className="pointer-events-none absolute -right-12 -top-16 h-44 w-44 rounded-full bg-white/20 blur-2xl" />
        <div className="relative">
          <h2 className="text-[26px] font-bold leading-[1.15] tracking-tight">
            {t('home.newWorkout')}
          </h2>
          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <Input
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
              aria-label={t('home.dateLabel')}
              className="h-12 min-w-0 flex-1 rounded-xl border-brand-block-ink/15 bg-white/25 text-[15px] font-semibold text-brand-block-ink shadow-none [color-scheme:light] focus-visible:border-brand-block-ink/40 focus-visible:ring-brand-block-ink/20"
            />
            <Button
              variant="dark"
              size="lg"
              className="shrink-0"
              onClick={handleCreate}
              disabled={creating || !date}
            >
              <CalendarPlus size={18} />
              {t('home.create')}
            </Button>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-3 gap-2.5">
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">
            {week ? week.workouts : t('common.dash')}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">{t('home.workouts')}</p>
        </div>
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">{week ? week.sets : t('common.dash')}</p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">{t('home.sets')}</p>
        </div>
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">
            {week ? formatVolume(week.volume) : t('common.dash')}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">{t('home.volume')}</p>
        </div>
      </section>

      <section>
        <div className="mb-2.5 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-quiet">{t('home.recent')}</h2>
          {summaries && summaries.length > 0 ? (
            <Link
              to="/history"
              className="text-xs font-semibold text-brand transition-colors hover:text-brand-strong"
            >
              {t('home.allHistory')}
            </Link>
          ) : null}
        </div>
        {summaries === undefined ? (
          <div className="h-24 animate-pulse rounded-2xl border border-line bg-panel" />
        ) : summaries.length ? (
          <div className="space-y-2.5">
            {summaries.map((summary) => (
              <WorkoutSummaryCard key={summary.workout.id} summary={summary} />
            ))}
          </div>
        ) : (
          <EmptyState icon={Plus} title={t('home.empty')} />
        )}
      </section>
    </div>
  );
}
