import { Link } from 'react-router-dom';
import { ChevronDown, Star } from 'lucide-react';
import type {
  ExerciseInsight,
  ExerciseSignal,
  MuscleInsight,
  MuscleLevel,
} from '../lib/training';
import { trendLabel } from '../lib/training';
import { cn, formatNumber } from '../lib/utils';
import { useI18n } from '../lib/i18n';

const STATUS_CLASSES = {
  brand: 'border-brand/30 bg-brand/10 text-brand',
  warn: 'border-warn/30 bg-warn/10 text-warn',
  danger: 'border-danger/30 bg-danger/10 text-danger',
  quiet: 'border-line bg-panel-2 text-quiet',
} satisfies Record<MuscleInsight['statusTone'], string>;

const LEVEL_BAR_CLASSES: Record<MuscleLevel, string> = {
  none: 'bg-quiet/30',
  start: 'bg-quiet',
  base: 'bg-warn',
  working: 'bg-brand/70',
  good: 'bg-brand',
  strong: 'bg-brand-strong',
};

const LEVEL_TEXT_CLASSES: Record<MuscleLevel, string> = {
  none: 'text-quiet',
  start: 'text-quiet',
  base: 'text-warn',
  working: 'text-brand',
  good: 'text-brand',
  strong: 'text-brand-strong',
};

const SIGNAL_CLASSES: Record<ExerciseSignal, string> = {
  increase: 'text-brand',
  reps: 'text-warn',
  hold: 'text-quiet',
  deload: 'text-danger',
};

interface MuscleGroupCardProps {
  group: MuscleInsight;
  expanded: boolean;
  onToggle: () => void;
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-panel-2/60 px-2.5 py-2">
      <p className="text-[10px] font-medium text-quiet">{label}</p>
      <p className="mt-0.5 truncate text-xs font-semibold text-ink tnum">{value}</p>
    </div>
  );
}

function ExerciseRow({ exercise }: { exercise: ExerciseInsight }) {
  return (
    <div className="rounded-xl bg-panel-2/60 px-3 py-2.5">
      <div className="flex items-start justify-between gap-2">
        <Link
          to={`/exercises/${exercise.exerciseId}`}
          className="min-w-0 truncate text-xs font-semibold text-ink transition-colors hover:text-brand"
        >
          {exercise.name}
        </Link>
        <span className={cn('shrink-0 text-[10px] font-semibold', SIGNAL_CLASSES[exercise.signal])}>
          {exercise.signalLabel}
        </span>
      </div>
      <p className="mt-0.5 text-[11px] text-quiet tnum">
        {exercise.lastSetLabel} · {exercise.lastDateLabel}
      </p>
      <p className="mt-1 text-[11px] leading-relaxed text-ink/75">{exercise.suggestion}</p>
    </div>
  );
}

export function MuscleGroupCard({ group, expanded, onToggle }: MuscleGroupCardProps) {
  const { t } = useI18n();
  const panelId = `muscle-panel-${group.id}`;
  const meta = group.hasData
    ? t('coachCard.meta', {
        weekly: formatNumber(group.weeklySets),
        target: group.targetSets,
        last: group.lastLabel,
      })
    : t('coachCard.noSets');

  return (
    <section className="overflow-hidden rounded-2xl border border-line bg-panel">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        aria-controls={panelId}
        className="w-full px-4 pb-3 pt-3.5 text-left"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
              <span className="text-[15px] font-semibold text-ink">{group.label}</span>
              {group.isFocus ? <Star size={11} className="fill-brand text-brand" /> : null}
              <span
                className={cn(
                  'rounded-full border px-1.5 py-0.5 text-[9px] font-semibold',
                  STATUS_CLASSES[group.statusTone],
                )}
              >
                {group.statusLabel}
              </span>
            </div>
            <p className="mt-1 text-[11px] text-quiet tnum">{meta}</p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <div className="text-right">
              <p
                className={cn(
                  'text-lg font-semibold leading-none tracking-tight tnum',
                  LEVEL_TEXT_CLASSES[group.level],
                )}
              >
                {group.hasData ? group.score : t('common.dash')}
              </p>
              <p className="mt-1 text-[10px] font-medium text-quiet">{group.levelLabel}</p>
            </div>
            <ChevronDown
              size={16}
              className={cn('text-quiet transition-transform', expanded && 'rotate-180')}
            />
          </div>
        </div>
        <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-panel-2">
          <div
            className={cn('h-full rounded-full transition-[width] duration-300', LEVEL_BAR_CLASSES[group.level])}
            style={{ width: `${group.hasData ? Math.max(4, group.score) : 0}%` }}
          />
        </div>
      </button>

      {expanded ? (
        <div id={panelId} className="border-t border-line/60 px-4 pb-4 pt-3.5">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat
              label={t('coachCard.sets')}
              value={
                group.hasData
                  ? `${formatNumber(group.weeklySets)} / ${group.targetSets}`
                  : t('common.dash')
              }
            />
            <Stat
              label={t('coachCard.frequency')}
              value={
                group.hasData
                  ? `${formatNumber(group.weeklyFrequency)} ${t('units.perWeek')}`
                  : t('common.dash')
              }
            />
            <Stat
              label={t('coachCard.avgReps')}
              value={
                group.hasData && group.lastSessionAvgReps > 0
                  ? `~${formatNumber(group.lastSessionAvgReps, 0)}`
                  : t('common.dash')
              }
            />
            <Stat
              label={t('coachCard.trend')}
              value={
                group.hasData && group.weeklySets > 0
                  ? trendLabel(group.trend)
                  : t('common.dash')
              }
            />
          </div>

          <p className="mt-2 text-[11px] leading-relaxed text-quiet">
            {t('coachCard.hintTarget', { hint: group.hint, target: group.targetSets })}
          </p>
          {group.secondarySources.length ? (
            <p className="mt-1 text-[11px] leading-relaxed text-quiet">
              {t('coachCard.secondarySources', {
                names: group.secondarySources.join(', '),
              })}
            </p>
          ) : null}
          {group.hasData ? (
            <p className="mt-1 text-[11px] leading-relaxed text-quiet">
              {t('coachCard.recovery', { hours: group.recoveryHours })}
            </p>
          ) : null}

          {group.actions.length ? (
            <div className="mt-3 space-y-1.5">
              {group.actions.map((action) => (
                <p key={action} className="flex gap-2 text-xs leading-relaxed text-ink/80">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-brand" />
                  <span>{action}</span>
                </p>
              ))}
            </div>
          ) : null}

          {group.exercises.length ? (
            <div className="mt-3 border-t border-line/60 pt-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-quiet">
                {t('coachCard.exercises')}
              </p>
              <div className="mt-2 space-y-2">
                {group.exercises.map((exercise) => (
                  <ExerciseRow key={exercise.exerciseId} exercise={exercise} />
                ))}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
