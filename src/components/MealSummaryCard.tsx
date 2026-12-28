import { Link } from 'react-router-dom';
import { ChevronRight, Utensils } from 'lucide-react';
import type { JournalSummary, MealSummary } from '../lib/queries';
import { mealTypeLabel } from '../lib/nutrition';
import { dateKeyToTs, formatRelativeDay } from '../lib/utils';
import { useI18n } from '../lib/i18n';
import { WorkoutSummaryCard } from './WorkoutSummaryCard';

export function MealSummaryCard({ summary }: { summary: MealSummary }) {
  const { t } = useI18n();
  const { meal, foodNames, itemCount } = summary;
  return (
    <Link
      to={`/meal/${meal.id}`}
      className="block rounded-2xl border border-line bg-panel p-4 transition-colors hover:border-line-strong"
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-brand/10 text-brand">
            <Utensils size={14} />
          </span>
          <p className="truncate text-sm font-semibold">
            {mealTypeLabel(meal.mealType)}
            {meal.time ? <span className="font-medium text-quiet">, {meal.time}</span> : null}
          </p>
        </div>
        <ChevronRight size={16} className="shrink-0 text-quiet" />
      </div>
      <p className="mt-1 text-xs text-quiet tnum">
        {formatRelativeDay(dateKeyToTs(meal.date))} · {t('common.items', { count: itemCount })}
      </p>
      {foodNames.length ? (
        <p className="mt-2.5 line-clamp-2 text-[13px] leading-relaxed text-ink/85">
          {foodNames.join(' · ')}
        </p>
      ) : (
        <p className="mt-2 text-xs text-quiet">{t('meal.emptyItems')}</p>
      )}
    </Link>
  );
}

export function JournalEntryCard({ summary }: { summary: JournalSummary }) {
  return summary.kind === 'workout' ? (
    <WorkoutSummaryCard summary={summary.workout} />
  ) : (
    <MealSummaryCard summary={summary.meal} />
  );
}
