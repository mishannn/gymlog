import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useNavigationType, useSearchParams } from 'react-router-dom';
import { ChevronDown, Dumbbell, Plus, Search, SlidersHorizontal } from 'lucide-react';
import { useAllExercises } from '../lib/queries';
import { createWorkoutWithExercise } from '../lib/repo';
import {
  CATEGORY_ORDER,
  EQUIPMENT_ORDER,
  categoryLabel,
  equipmentLabel,
} from '../lib/labels';
import type { Exercise } from '../lib/types';
import { cn } from '../lib/utils';
import { ExerciseListItem } from './ExerciseListItem';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageLoading } from '@/components/ui/PageState';
import { useI18n } from '../lib/i18n';

const RESULT_LIMIT = 200;
const FILTER_DEFAULTS = { q: '', category: 'all', equipment: 'all' } as const;
const FILTER_KEYS = Object.keys(FILTER_DEFAULTS) as (keyof typeof FILTER_DEFAULTS)[];

type Filters = { [Key in keyof typeof FILTER_DEFAULTS]: string };
type FilterPatch = Partial<Filters>;

function readFilters(searchParams: URLSearchParams): Filters {
  return {
    q: searchParams.get('q') ?? FILTER_DEFAULTS.q,
    category: searchParams.get('category') ?? FILTER_DEFAULTS.category,
    equipment: searchParams.get('equipment') ?? FILTER_DEFAULTS.equipment,
  };
}

function writeFilters(filters: Filters) {
  const params = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const value = filters[key];
    if (value && value !== FILTER_DEFAULTS[key]) params.set(key, value);
  }
  return params;
}

export function ExerciseCatalogView() {
  const { t, locale } = useI18n();
  const exercises = useAllExercises();
  const navigate = useNavigate();
  const navigationType = useNavigationType();
  const [searchParams, setSearchParams] = useSearchParams();
  const [filters, setFilters] = useState<Filters>(() => readFilters(searchParams));
  const [addingId, setAddingId] = useState<string | null>(null);
  const { q: query, category, equipment } = filters;

  useEffect(() => {
    // Filter edits replace the current history entry; everything else
    // (back/forward, links) should restore the filter from the URL.
    if (navigationType === 'REPLACE') return;
    setFilters(readFilters(searchParams));
  }, [navigationType, searchParams]);

  const updateFilters = (patch: FilterPatch) => {
    const next = { ...filters, ...patch };
    setFilters(next);
    const params = new URLSearchParams(searchParams);
    for (const key of FILTER_KEYS) {
      const value = next[key];
      if (value && value !== FILTER_DEFAULTS[key]) params.set(key, value);
      else params.delete(key);
    }
    setSearchParams(params, { replace: true });
  };

  const openExercise = (id: string) => {
    const search = writeFilters(filters).toString();
    navigate(`/exercises/${id}`, {
      state: { from: `/catalog${search ? `?${search}` : ''}` },
    });
  };

  const equipmentOptions = useMemo(() => {
    const present = new Set((exercises ?? []).map((exercise) => exercise.equipment));
    const ordered = EQUIPMENT_ORDER.filter((value) => present.has(value));
    const extra = [...present]
      .filter((value) => !(EQUIPMENT_ORDER as readonly string[]).includes(value))
      .sort((a, b) =>
        equipmentLabel(a).localeCompare(equipmentLabel(b), locale === 'ru' ? 'ru' : 'en'),
      );
    return [...ordered, ...extra];
  }, [exercises, locale]);

  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase().replace(/ё/g, 'е');
    return (exercises ?? []).filter((exercise) => {
      if (category !== 'all' && exercise.category !== category) return false;
      if (equipment !== 'all' && exercise.equipment !== equipment) return false;
      if (normalized && !exercise.searchText.includes(normalized)) return false;
      return true;
    });
  }, [exercises, query, category, equipment]);

  const visible = filtered.slice(0, RESULT_LIMIT);

  const handleQuickAdd = async (exercise: Exercise) => {
    if (addingId) return;
    setAddingId(exercise.id);
    try {
      const workoutId = await createWorkoutWithExercise(exercise.id);
      navigate(`/workout/${workoutId}`);
    } finally {
      setAddingId(null);
    }
  };

  if (exercises === undefined) return <PageLoading />;

  const tag = locale === 'ru' ? 'ru-RU' : 'en-US';

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <div className="relative min-w-0 flex-1">
          <Search
            size={17}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-quiet"
          />
          <Input
            value={query}
            onChange={(event) => updateFilters({ q: event.target.value })}
            placeholder={t('catalog.searchPlaceholder')}
            className="h-11 rounded-xl border-border bg-card pl-9"
          />
        </div>
        <Link
          to="/manage"
          aria-label={t('catalog.manageAria')}
          className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border border-line bg-panel-2 text-quiet transition-colors hover:text-ink"
        >
          <SlidersHorizontal size={17} />
        </Link>
      </div>

      <div className="no-scrollbar -mx-4 flex gap-1.5 overflow-x-auto px-4">
        <button
          type="button"
          onClick={() => updateFilters({ category: 'all' })}
          className={cn(
            'h-8 shrink-0 rounded-full border px-3 text-xs font-medium transition-colors',
            category === 'all'
              ? 'border-brand bg-brand text-brand-ink'
              : 'border-line bg-panel-2 text-quiet hover:text-ink',
          )}
        >
          {t('catalog.all')}
        </button>
        {CATEGORY_ORDER.map((value) => (
          <button
            key={value}
            type="button"
            onClick={() => updateFilters({ category: value })}
            className={cn(
              'h-8 shrink-0 rounded-full border px-3 text-xs font-medium transition-colors',
              category === value
                ? 'border-brand bg-brand text-brand-ink'
                : 'border-line bg-panel-2 text-quiet hover:text-ink',
            )}
          >
            {categoryLabel(value)}
          </button>
        ))}
      </div>

      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-quiet tnum">
          {t('common.matches', { count: filtered.length })}
        </span>
        <div className="relative w-44">
          <select
            value={equipment}
            onChange={(event) => updateFilters({ equipment: event.target.value })}
            className="h-9 w-full appearance-none rounded-lg border border-line bg-panel-2 px-3 pr-8 text-xs text-ink outline-none focus:border-line-strong"
          >
            <option value="all">{t('catalog.anyEquipment')}</option>
            {equipmentOptions.map((value) => (
              <option key={value} value={value}>
                {equipmentLabel(value)}
              </option>
            ))}
          </select>
          <ChevronDown
            size={14}
            className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-quiet"
          />
        </div>
      </div>

      {!exercises.length && !query.trim() && category === 'all' && equipment === 'all' ? (
        <EmptyState
          icon={Dumbbell}
          title={t('catalog.emptyTitle')}
          description={t('catalog.emptyDescription')}
          action={
            <Button asChild>
              <Link to="/manage">
                <Plus size={16} />
                {t('catalog.addCustom')}
              </Link>
            </Button>
          }
        />
      ) : visible.length ? (
        <div className="divide-y divide-line/60">
          {visible.map((exercise) => {
            const adding = addingId === exercise.id;
            return (
              <ExerciseListItem
                key={exercise.id}
                exercise={exercise}
                onClick={() => openExercise(exercise.id)}
                trailing={
                  <button
                    type="button"
                    onClick={() => handleQuickAdd(exercise)}
                    aria-label={t('catalog.addToWorkoutAria')}
                    disabled={Boolean(addingId)}
                    className="grid h-9 w-9 place-items-center rounded-lg border border-line bg-panel-2 text-quiet transition-colors hover:text-ink disabled:opacity-40"
                  >
                    {adding ? (
                      <span className="h-4 w-4 animate-spin rounded-full border-2 border-quiet border-t-transparent" />
                    ) : (
                      <Plus size={16} />
                    )}
                  </button>
                }
              />
            );
          })}
        </div>
      ) : (
        <p className="px-2 py-12 text-center text-sm text-quiet">{t('catalog.nothingFound')}</p>
      )}

      {filtered.length > RESULT_LIMIT ? (
        <p className="px-2 text-center text-[11px] text-quiet">
          {t('catalog.limit', {
            limit: RESULT_LIMIT,
            total: filtered.length.toLocaleString(tag),
          })}
        </p>
      ) : null}
    </div>
  );
}
