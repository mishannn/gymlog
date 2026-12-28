import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CalendarDays, Plus, Utensils } from 'lucide-react';
import { useJournalSummaries, type JournalSummary } from '../lib/queries';
import { createMeal, createWorkout } from '../lib/repo';
import { JournalEntryCard } from '../components/MealSummaryCard';
import { EmptyState } from '../components/ui/EmptyState';
import { Button } from '@/components/ui/button';
import { PageLoading } from '../components/ui/PageState';
import { dateKeyToTs, formatMonthYear } from '../lib/utils';
import {
  currentTimeValue,
  mealTypeForTime,
} from '../lib/nutrition';
import { useI18n } from '../lib/i18n';
import { cn } from '../lib/utils';

type JournalFilter = 'all' | 'workouts' | 'meals';

export function HistoryPage() {
  const summaries = useJournalSummaries();
  const navigate = useNavigate();
  const { t } = useI18n();
  const [creating, setCreating] = useState<'workout' | 'meal' | null>(null);
  const [filter, setFilter] = useState<JournalFilter>('all');

  const handleCreateWorkout = async () => {
    if (creating) return;
    setCreating('workout');
    try {
      const id = await createWorkout();
      navigate(`/workout/${id}`);
    } finally {
      setCreating(null);
    }
  };

  const handleCreateMeal = async () => {
    if (creating) return;
    setCreating('meal');
    try {
      const now = new Date();
      const meal = await createMeal({
        time: currentTimeValue(now),
        mealType: mealTypeForTime(now),
      });
      navigate(`/meal/${meal.id}`, { state: { new: true } });
    } finally {
      setCreating(null);
    }
  };

  if (summaries === undefined) return <PageLoading />;

  const filtered = summaries.filter((summary) => {
    if (filter === 'workouts') return summary.kind === 'workout';
    if (filter === 'meals') return summary.kind === 'meal';
    return true;
  });

  const groups: Array<{ label: string; items: JournalSummary[] }> = [];
  for (const summary of filtered) {
    const date = summary.kind === 'workout' ? summary.workout.workout.date : summary.meal.meal.date;
    const label = formatMonthYear(dateKeyToTs(date));
    const lastGroup = groups[groups.length - 1];
    if (lastGroup && lastGroup.label === label) lastGroup.items.push(summary);
    else groups.push({ label, items: [summary] });
  }

  const filters: Array<{ value: JournalFilter; label: string }> = [
    { value: 'all', label: t('history.filterAll') },
    { value: 'workouts', label: t('history.filterWorkouts') },
    { value: 'meals', label: t('history.filterMeals') },
  ];

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-[13px] font-medium text-quiet tnum">
            {summaryCaption(summaries.length, t)}
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t('history.title')}</h1>
        </div>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void handleCreateMeal()}
            disabled={creating !== null}
          >
            <Utensils size={15} />
            {t('history.newMeal')}
          </Button>
          <Button
            size="sm"
            onClick={() => void handleCreateWorkout()}
            disabled={creating !== null}
          >
            <Plus size={15} />
            {t('history.new')}
          </Button>
        </div>
      </header>

      <div className="grid grid-cols-3 gap-1 rounded-xl border border-border bg-card p-1">
        {filters.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => setFilter(item.value)}
            aria-pressed={filter === item.value}
            className={cn(
              'h-8 rounded-lg px-2 text-xs font-semibold transition-colors',
              filter === item.value
                ? 'bg-secondary text-foreground'
                : 'text-quiet hover:text-ink',
            )}
          >
            {item.label}
          </button>
        ))}
      </div>

      {summaries.length === 0 ? (
        <EmptyState
          icon={CalendarDays}
          title={t('history.emptyTitle')}
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button onClick={() => void handleCreateWorkout()} disabled={creating !== null}>
                <Plus size={16} />
                {t('history.create')}
              </Button>
              <Button
                variant="secondary"
                onClick={() => void handleCreateMeal()}
                disabled={creating !== null}
              >
                <Utensils size={16} />
                {t('history.createMeal')}
              </Button>
            </div>
          }
        />
      ) : filtered.length === 0 ? (
        <p className="px-2 py-12 text-center text-sm text-quiet">{t('history.filterEmpty')}</p>
      ) : (
        <div className="space-y-6">
          {groups.map((group) => (
            <section key={group.label}>
              <h2 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-quiet">
                {group.label}
              </h2>
              <div className="space-y-2.5">
                {group.items.map((summary) => (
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
            </section>
          ))}
        </div>
      )}
    </div>
  );
}

function summaryCaption(
  total: number,
  t: ReturnType<typeof useI18n>['t'],
) {
  return total ? t('history.recordsCount', { count: total }) : t('history.emptyCount');
}
