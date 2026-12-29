import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CalendarPlus, Plus, Utensils } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { EmptyState } from '../components/ui/EmptyState';
import { JournalEntryCard } from '../components/MealSummaryCard';
import { useJournalSummaries, useTodayNutrition, useWeekStats } from '../lib/queries';
import { createMeal, createWorkout } from '../lib/repo';
import {
  currentTimeValue,
  FOOD_MACRO_KEYS,
  formatCalories,
  formatMacros,
  mealTypeForTime,
} from '../lib/nutrition';
import { capitalize, formatDate, formatVolume, todayKey } from '../lib/utils';
import { useI18n } from '../lib/i18n';

export function HomePage() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const week = useWeekStats();
  const todayNutrition = useTodayNutrition();
  const summaries = useJournalSummaries(3);
  const [date, setDate] = useState(todayKey);
  const [creating, setCreating] = useState<'workout' | 'meal' | null>(null);

  const today = todayNutrition?.nutrition;
  const todayCalories = today?.calories;
  const todayMacros = today
    ? formatMacros(
        {
          protein: today.protein.total,
          fat: today.fat.total,
          carbs: today.carbs.total,
        },
        FOOD_MACRO_KEYS.some((key) => today[key].incomplete),
      )
    : '';

  const handleCreateWorkout = async () => {
    if (!date || creating) return;
    setCreating('workout');
    try {
      const id = await createWorkout(date);
      navigate(`/workout/${id}`);
    } finally {
      setCreating(null);
    }
  };

  const handleCreateMeal = async () => {
    if (!date || creating) return;
    setCreating('meal');
    try {
      const now = new Date();
      const meal = await createMeal({
        date,
        time: currentTimeValue(now),
        mealType: mealTypeForTime(now),
      });
      navigate(`/meal/${meal.id}`, { state: { new: true } });
    } finally {
      setCreating(null);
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
            {t('home.newEntry')}
          </h2>
          <Input
            type="date"
            value={date}
            onChange={(event) => setDate(event.target.value)}
            aria-label={t('home.dateLabel')}
            className="mt-4 h-12 w-full min-w-0 rounded-xl border-brand-block-ink/15 bg-white/25 text-[15px] font-semibold text-brand-block-ink shadow-none [color-scheme:light] focus-visible:border-brand-block-ink/40 focus-visible:ring-brand-block-ink/20"
          />
          <div className="mt-2 grid grid-cols-2 gap-2">
            <Button
              variant="dark"
              size="lg"
              className="min-w-0 px-3"
              onClick={() => void handleCreateWorkout()}
              disabled={creating !== null || !date}
            >
              <CalendarPlus size={18} />
              {t('home.workoutAction')}
            </Button>
            <Button
              variant="secondary"
              size="lg"
              className="min-w-0 border-white/20 bg-white/25 px-3 text-brand-block-ink hover:border-white/40 hover:bg-white/35"
              onClick={() => void handleCreateMeal()}
              disabled={creating !== null || !date}
            >
              <Utensils size={18} />
              {t('home.mealAction')}
            </Button>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">
            {week ? week.workouts : t('common.dash')}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">{t('home.workouts')}</p>
        </div>
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">
            {week ? week.sets : t('common.dash')}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">{t('home.sets')}</p>
        </div>
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">
            {week ? formatVolume(week.volume) : t('common.dash')}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">{t('home.volume')}</p>
        </div>
        <div className="rounded-2xl border border-line bg-panel px-3 py-3.5">
          <p className="text-xl font-semibold tracking-tight tnum">
            {!todayCalories || todayCalories.total === null
              ? t('common.dash')
              : formatCalories(todayCalories.total, todayCalories.incomplete)}
          </p>
          <p className="mt-0.5 text-[11px] font-medium text-quiet">
            {t('home.caloriesToday')}
          </p>
          {todayMacros ? (
            <p className="mt-1 truncate text-[10px] text-quiet tnum">{todayMacros}</p>
          ) : null}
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
              <JournalEntryCard
                key={
                  summary.kind === 'workout'
                    ? `workout-${summary.workout.workout.id}`
                    : `meal-${summary.meal.meal.id}`
                }
                summary={summary}
              />
            ))}
          </div>
        ) : (
          <EmptyState icon={Plus} title={t('home.empty')} />
        )}
      </section>
    </div>
  );
}
