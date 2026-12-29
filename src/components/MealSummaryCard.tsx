import { Link } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import type { JournalSummary, MealSummary } from '../lib/queries';
import { FOOD_MACRO_KEYS, formatCalories, formatMacros, mealTypeLabel } from '../lib/nutrition';
import { dateKeyToTs, formatRelativeDay } from '../lib/utils';
import { useI18n } from '../lib/i18n';
import { WorkoutSummaryCard } from './WorkoutSummaryCard';

export function MealSummaryCard({ summary }: { summary: MealSummary }) {
  const { t } = useI18n();
  const { meal, foodNames, itemCount, nutrition } = summary;
  const { calories } = nutrition;
  const caloriesLabel =
    calories.total === null ? null : formatCalories(calories.total, calories.incomplete);
  const macrosLabel = formatMacros(
    {
      protein: nutrition.protein.total,
      fat: nutrition.fat.total,
      carbs: nutrition.carbs.total,
    },
    FOOD_MACRO_KEYS.some((key) => nutrition[key].incomplete),
  );
  return (
    <Link
      to={`/meal/${meal.id}`}
      className="block rounded-2xl border border-line bg-panel p-4 transition-colors hover:border-line-strong"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm font-semibold">
          {formatRelativeDay(dateKeyToTs(meal.date))}
          {meal.time ? <span className="text-quiet">, {meal.time}</span> : null}
        </p>
        <ChevronRight size={16} className="shrink-0 text-quiet" />
      </div>
      <p className="mt-1 text-xs text-quiet tnum">
        {mealTypeLabel(meal.mealType)} · {t('common.items', { count: itemCount })}
        {caloriesLabel ? ` · ${caloriesLabel}` : ''}
        {macrosLabel ? ` · ${macrosLabel}` : ''}
      </p>
      {foodNames.length ? (
        <p className="mt-2.5 line-clamp-2 text-[13px] leading-relaxed text-ink/85">
          {foodNames.join(' · ')}
        </p>
      ) : (
        <p className="mt-2.5 text-xs text-quiet">{t('meal.emptyItems')}</p>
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
