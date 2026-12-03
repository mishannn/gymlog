import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, Search, SlidersHorizontal } from 'lucide-react';
import type { Exercise } from '../lib/types';
import { useAllExercises, useRecentExercises } from '../lib/queries';
import {
  CATEGORY_ORDER,
  EQUIPMENT_ORDER,
  categoryLabel,
  equipmentLabel,
  exerciseDisplayName,
} from '../lib/labels';
import { cn } from '../lib/utils';
import { useI18n } from '../lib/i18n';
import { ResponsiveSheet } from '@/components/ui/responsive-sheet';
import { Input } from '@/components/ui/input';
import { ExerciseListItem } from './ExerciseListItem';

const RESULT_LIMIT = 120;

function normalizeSearch(value: string) {
  return value
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/\s+/g, ' ');
}

interface ExercisePickerProps {
  open: boolean;
  onClose: () => void;
  onPick: (exercise: Exercise) => void;
  title?: string;
  subtitle?: string;
  initialQuery?: string;
}

export function ExercisePicker({
  open,
  onClose,
  onPick,
  title,
  subtitle,
  initialQuery = '',
}: ExercisePickerProps) {
  const { t, locale } = useI18n();
  const exercises = useAllExercises();
  const recent = useRecentExercises(5);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [equipment, setEquipment] = useState('all');

  useEffect(() => {
    if (open) {
      setQuery(initialQuery);
      setCategory('all');
      setEquipment('all');
    }
  }, [open, initialQuery]);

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

  const prepared = useMemo(
    () =>
      (exercises ?? []).map((exercise) => ({
        exercise,
        corpus: normalizeSearch(exercise.searchText),
        sourceName: normalizeSearch(exercise.name),
        displayName: normalizeSearch(exerciseDisplayName(exercise)),
      })),
    [exercises],
  );

  const filtered = useMemo(() => {
    const phrase = normalizeSearch(query);
    const tokens = phrase ? phrase.split(' ').filter(Boolean) : [];
    const pool = prepared.filter(({ exercise }) => {
      if (category !== 'all' && exercise.category !== category) return false;
      if (equipment !== 'all' && exercise.equipment !== equipment) return false;
      return true;
    });

    const strict = tokens.length
      ? pool.filter(({ corpus }) => tokens.every((token) => corpus.includes(token)))
      : pool;
    const list =
      tokens.length && !strict.length
        ? pool.filter(({ corpus }) => tokens.some((token) => corpus.includes(token)))
        : strict;

    if (!tokens.length) return list.map(({ exercise }) => exercise);

    list.sort((a, b) => {
      const score = (item: (typeof list)[number]) => {
        const matchedTokens = tokens.filter((token) => item.corpus.includes(token)).length;
        if (item.sourceName === phrase) return -1000;
        if (item.displayName === phrase) return -900;
        if (item.sourceName.startsWith(phrase)) return -700;
        if (item.displayName.startsWith(phrase)) return -600;
        if (item.sourceName.includes(` ${phrase}`)) return -400;
        if (item.sourceName.includes(phrase)) return -350;
        if (item.corpus.includes(phrase)) return -150;
        return -matchedTokens * 10;
      };
      return (
        score(a) - score(b) ||
        a.sourceName.localeCompare(b.sourceName) ||
        a.displayName.localeCompare(b.displayName, locale === 'ru' ? 'ru' : 'en')
      );
    });
    return list.map(({ exercise }) => exercise);
  }, [prepared, query, category, equipment, locale]);

  const isDefaultView = !query.trim() && category === 'all' && equipment === 'all';
  const recentIds = new Set((recent ?? []).map((exercise) => exercise.id));
  const mainList = isDefaultView
    ? filtered.filter((exercise) => !recentIds.has(exercise.id))
    : filtered;
  const visible = mainList.slice(0, RESULT_LIMIT);

  return (
    <ResponsiveSheet
      open={open}
      onClose={onClose}
      title={title ?? t('catalog.pickExercise')}
      subtitle={
        subtitle ??
        (exercises
          ? t('common.exercises', { count: exercises.length })
          : t('app.splash'))
      }
    >
      <div className="sticky top-0 z-10 space-y-3 border-b border-line bg-card px-4 py-3">
        <div className="relative">
          <Search
            size={17}
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-quiet"
          />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t('catalog.searchPlaceholder')}
            className="h-11 rounded-xl border-border bg-secondary pl-9"
            autoFocus
          />
        </div>

        <div className="no-scrollbar -mx-1 flex gap-1.5 overflow-x-auto px-1">
          <button
            type="button"
            onClick={() => setCategory('all')}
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
              onClick={() => setCategory(value)}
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

        <div className="flex items-center gap-2">
          <span className="flex items-center gap-1.5 text-xs text-quiet">
            <SlidersHorizontal size={13} />
            {t('manage.equipment')}
          </span>
          <div className="relative ml-auto w-44">
            <select
              value={equipment}
              onChange={(event) => setEquipment(event.target.value)}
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
      </div>

      <div className="px-4 py-3">
        {isDefaultView && recent && recent.length > 0 ? (
          <section className="mb-4">
            <h3 className="mb-1 px-1 text-[11px] font-semibold uppercase tracking-wider text-quiet">
              {t('catalog.recent')}
            </h3>
            <div className="divide-y divide-line/60">
              {recent.map((exercise) => (
                <ExerciseListItem
                  key={exercise.id}
                  exercise={exercise}
                  onClick={() => onPick(exercise)}
                />
              ))}
            </div>
          </section>
        ) : null}

        {isDefaultView ? (
          <h3 className="mb-1 px-1 text-[11px] font-semibold uppercase tracking-wider text-quiet">
            {t('catalog.allExercises')}
          </h3>
        ) : null}

        {visible.length ? (
          <div className="divide-y divide-line/60">
            {visible.map((exercise) => (
              <ExerciseListItem
                key={exercise.id}
                exercise={exercise}
                onClick={() => onPick(exercise)}
              />
            ))}
          </div>
        ) : (
          <p className="px-2 py-10 text-center text-sm text-quiet">
            {t('catalog.nothingFound')}
          </p>
        )}

        {mainList.length > RESULT_LIMIT ? (
          <p className="px-2 pt-4 text-center text-[11px] text-quiet">
            {t('catalog.limitMore', {
              limit: RESULT_LIMIT,
              total: mainList.length.toLocaleString(locale === 'ru' ? 'ru-RU' : 'en-US'),
            })}
          </p>
        ) : null}
      </div>
    </ResponsiveSheet>
  );
}
