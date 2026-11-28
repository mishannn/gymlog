import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ChevronLeft, Dumbbell, Play, TrendingUp } from 'lucide-react';
import { PageLoading, PageNotFound } from '../components/ui/PageState';
import { Button } from '@/components/ui/button';
import {
  useExerciseById,
  useExerciseStats,
} from '../lib/queries';
import { createWorkoutWithExercise } from '../lib/repo';
import {
  categoryLabel,
  equipmentLabel,
  exerciseDisplayName,
  mediaUrl,
  targetLabel,
} from '../lib/labels';
import { formatDate, formatWeight, plural } from '../lib/utils';

export function ExerciseDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const exercise = useExerciseById(id);
  const stats = useExerciseStats(id);
  const [imageBroken, setImageBroken] = useState(false);
  const [working, setWorking] = useState(false);

  if (exercise === undefined) return <PageLoading />;
  if (exercise === null) return <PageNotFound message="Упражнение не найдено" />;

  const handleAdd = async () => {
    setWorking(true);
    try {
      const targetWorkoutId = await createWorkoutWithExercise(exercise.id);
      navigate(`/workout/${targetWorkoutId}`);
    } finally {
      setWorking(false);
    }
  };

  const gif = mediaUrl(exercise.gifPath);
  const chartData =
    stats?.points.map((point) => ({
      label: formatDate(point.ts, 'short'),
      value: stats.usesWeight ? point.maxWeight : point.totalReps,
    })) ?? [];

  return (
    <div className="space-y-5">
      <Link
        to="/exercises"
        className="inline-flex items-center gap-1 text-sm font-medium text-quiet transition-colors hover:text-ink"
      >
        <ChevronLeft size={17} />
        Каталог
      </Link>

      <div className="flex flex-col items-center text-center">
        <div className="grid aspect-square w-full max-w-[240px] place-items-center overflow-hidden rounded-3xl border border-line bg-panel">
          {gif && !imageBroken ? (
            <img
              src={gif}
              alt={`Техника: ${exerciseDisplayName(exercise)}`}
              loading="lazy"
              className="h-full w-full object-cover"
              onError={() => setImageBroken(true)}
            />
          ) : (
            <Dumbbell size={40} className="text-quiet" />
          )}
        </div>

        <h1 className="mt-4 max-w-[22rem] text-2xl font-semibold leading-tight tracking-tight">
          {exerciseDisplayName(exercise)}
        </h1>
        {exercise.nameRu && exercise.nameRu.toLowerCase() !== exercise.name.toLowerCase() ? (
          <p className="mt-1 text-sm capitalize text-quiet">{exercise.name}</p>
        ) : null}

        <div className="mt-3 flex flex-wrap justify-center gap-1.5">
          <span className="rounded-full border border-line bg-panel-2 px-2.5 py-1 text-[11px] font-medium text-quiet">
            {equipmentLabel(exercise.equipment)}
          </span>
          <span className="rounded-full border border-line bg-panel-2 px-2.5 py-1 text-[11px] font-medium text-quiet">
            {categoryLabel(exercise.category)}
          </span>
          <span className="rounded-full border border-brand/30 bg-brand/10 px-2.5 py-1 text-[11px] font-medium text-brand">
            {targetLabel(exercise.target)}
          </span>
        </div>
      </div>

      <Button variant="default" size="lg" className="w-full" onClick={handleAdd} disabled={working}>
        <Play size={17} fill="currentColor" />
        Новая тренировка с упражнением
      </Button>

      {exercise.secondaryMuscles.length ? (
        <p className="text-center text-[11px] leading-relaxed text-quiet">
          Также работают: {exercise.secondaryMuscles.map(targetLabel).join(', ')}
        </p>
      ) : null}

      <section className="rounded-2xl border border-line bg-panel p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold">Прогресс</h2>
            <p className="mt-0.5 text-[11px] text-quiet">
              {stats ? (
                stats.totalWorkouts > 0 ? (
                  <>
                    {stats.totalWorkouts}{' '}
                    {plural(stats.totalWorkouts, ['тренировка', 'тренировки', 'тренировок'])} с
                    упражнением
                  </>
                ) : (
                  'Пока нет данных'
                )
              ) : (
                'Считаем…'
              )}
            </p>
          </div>
          {stats && stats.totalWorkouts > 0 ? (
            <div className="text-right">
              <p className="text-xl font-semibold leading-none tracking-tight tnum text-brand">
                {stats.usesWeight ? `${formatWeight(stats.pr)} кг` : `${stats.prReps} повт`}
              </p>
              <p className="mt-1 text-[10px] font-medium text-quiet">личный рекорд</p>
            </div>
          ) : null}
        </div>

        {stats === undefined || stats === null ? (
          <div className="mt-4 h-40 animate-pulse rounded-xl bg-panel-2" />
        ) : stats.totalWorkouts === 0 ? null : (
          <div className="mt-3">
            <div className="mb-1.5 flex items-center gap-1.5 text-[11px] text-quiet">
              <TrendingUp size={13} className="text-brand" />
              {stats.usesWeight ? 'Максимальный вес по тренировкам' : 'Повторения за тренировку'}
            </div>
            <div className="h-44 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 8, right: 6, bottom: 0, left: 8 }}>
                  <CartesianGrid stroke="var(--color-line)" vertical={false} />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={false}
                    tick={{ fill: 'var(--color-muted)', fontSize: 10 }}
                    minTickGap={16}
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    tick={{ fill: 'var(--color-muted)', fontSize: 10 }}
                    width={34}
                  />
                  <Tooltip
                    cursor={{ stroke: 'var(--color-line-strong)' }}
                    contentStyle={{
                      background: 'var(--color-panel-2)',
                      border: '1px solid var(--color-line)',
                      borderRadius: 12,
                      fontSize: 12,
                      color: 'var(--color-ink)',
                    }}
                    labelStyle={{ color: 'var(--color-muted)' }}
                  />
                  <Line
                    type="monotone"
                    dataKey="value"
                    name={stats.usesWeight ? 'Макс. вес, кг' : 'Повторения'}
                    stroke="var(--color-brand)"
                    strokeWidth={2.5}
                    dot={{ r: 3, fill: 'var(--color-brand)', strokeWidth: 0 }}
                    activeDot={{ r: 4 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </section>

      <section>
        <h2 className="mb-2.5 text-sm font-semibold">Техника</h2>
        {exercise.instructionStepsRu.length ? (
          <ol className="space-y-2.5">
            {exercise.instructionStepsRu.map((step, index) => (
              <li key={`${index}-${step.slice(0, 12)}`} className="flex gap-3">
                <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-panel-2 text-[10px] font-semibold text-brand">
                  {index + 1}
                </span>
                <p className="text-[13px] leading-relaxed text-ink/85">{step}</p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="rounded-xl border border-dashed border-line px-3 py-4 text-xs text-quiet">
            Инструкция пока не добавлена.
          </p>
        )}
      </section>

      <p className="pb-2 text-[10px] leading-relaxed text-quiet/60">
        Упражнение из открытого{' '}
        <a
          href="https://github.com/hasaneyldrm/exercises-dataset"
          target="_blank"
          rel="noreferrer"
          className="underline underline-offset-2 hover:text-quiet"
        >
          exercises-dataset
        </a>{' '}
        (данные — MIT). Медиа: ©{' '}
        <a
          href="https://gymvisual.com/"
          target="_blank"
          rel="noreferrer"
          className="underline underline-offset-2 hover:text-quiet"
        >
          Gym visual
        </a>
        .
      </p>
    </div>
  );
}
