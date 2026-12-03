import { Link } from 'react-router-dom';
import { ChevronRight } from 'lucide-react';
import type { WorkoutSummary } from '../lib/queries';
import {
  dateKeyToTs,
  formatDuration,
  formatRelativeDay,
  formatVolume,
  workoutDurationMs,
  workoutTimeLabel,
} from '../lib/utils';
import { useI18n } from '../lib/i18n';

export function WorkoutSummaryCard({ summary }: { summary: WorkoutSummary }) {
  const { t } = useI18n();
  const { workout, exerciseNames, setCount, volume } = summary;
  const timeLabel = workoutTimeLabel(workout);
  const duration = workoutDurationMs(workout);

  return (
    <Link
      to={`/workout/${workout.id}`}
      className="block rounded-2xl border border-line bg-panel p-4 transition-colors hover:border-line-strong"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm font-semibold">
          {formatRelativeDay(dateKeyToTs(workout.date))}
          {timeLabel ? <span className="text-quiet">, {timeLabel}</span> : null}
        </p>
        <ChevronRight size={16} className="shrink-0 text-quiet" />
      </div>
      <p className="mt-1 text-xs text-quiet tnum">
        {duration ? `${formatDuration(duration)} · ` : ''}
        {t('common.sets', { count: setCount })} · {formatVolume(volume)}
      </p>
      {exerciseNames.length ? (
        <p className="mt-2.5 line-clamp-2 text-[13px] leading-relaxed text-ink/85">
          {exerciseNames.join(' · ')}
        </p>
      ) : null}
    </Link>
  );
}
