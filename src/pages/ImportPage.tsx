import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  ChevronLeft,
  FileSpreadsheet,
  Loader2,
  Pencil,
  RotateCcw,
  Search,
  SkipForward,
  Upload,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ExercisePicker } from '../components/ExercisePicker';
import { ExerciseThumb } from '../components/ExerciseListItem';
import { useAllExercisesIncludingHidden } from '../lib/queries';
import { importWorkouts } from '../lib/transfer';
import {
  IMPORT_FIELDS,
  analyzeCsv,
  autoMatchExercise,
  buildExerciseMatchIndex,
  buildImportWorkouts,
  emptyColumnMapping,
  findExerciseMatches,
  guessColumnMapping,
  looksLikeHeader,
  type ColumnMapping,
  type ImportAnalysis,
  type ImportBuildResult,
  type ImportExerciseName,
  type ImportField,
  type ImportFieldDefinition,
} from '../lib/import';
import { parseCsv, readCsvFile, type CsvParseResult } from '../lib/csv';
import { exerciseDisplayName, exerciseMeta } from '../lib/labels';
import { cn, dateKeyToTs, formatDate, formatWeight, workoutTimeLabel } from '../lib/utils';
import { t, useI18n } from '../lib/i18n';
import type { Exercise } from '../lib/types';

type Step = 'file' | 'columns' | 'exercises' | 'preview';
type ExerciseChoice = string | 'skip';

const STEP_TITLES: Record<Step, 'import.step.file' | 'import.step.columns' | 'import.step.exercises' | 'import.step.preview'> = {
  file: 'import.step.file',
  columns: 'import.step.columns',
  exercises: 'import.step.exercises',
  preview: 'import.step.preview',
};

function buildHeaders(rows: string[][], withHeader: boolean) {
  const width = rows.reduce((max, row) => Math.max(max, row.length), 0);
  if (!withHeader) {
    return Array.from({ length: width }, (_, index) => t('import.columnN', { number: index + 1 }));
  }
  const headerRow = rows[0] ?? [];
  return Array.from({ length: width }, (_, index) => {
    const value = (headerRow[index] ?? '').trim();
    return value || t('import.columnN', { number: index + 1 });
  });
}

function rowCountLabel(item: ImportExerciseName) {
  if (item.setCount > 0) {
    return t('common.sets', { count: item.setCount });
  }
  return t('common.rows', { count: item.rowCount });
}

function setsPreview(sets: Array<{ weight: number; reps: number }>) {
  const visible = sets
    .slice(0, 2)
    .map((set) =>
      set.weight > 0
        ? `${formatWeight(set.weight)}×${set.reps}`
        : t('import.repsShort', { reps: set.reps }),
    );
  const suffix = sets.length > 2 ? ` +${sets.length - 2}` : '';
  return visible.join(' · ') + suffix;
}

export function ImportPage() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const exercises = useAllExercisesIncludingHidden();
  const [step, setStep] = useState<Step>('file');
  const [fileName, setFileName] = useState('');
  const [parsed, setParsed] = useState<CsvParseResult | null>(null);
  const [hasHeader, setHasHeader] = useState(true);
  const [mapping, setMapping] = useState<ColumnMapping>(emptyColumnMapping);
  const [choices, setChoices] = useState<Record<string, ExerciseChoice>>({});
  const [picker, setPicker] = useState<{ key: string; name: string; count: string } | null>(null);
  const [onlyUnmatched, setOnlyUnmatched] = useState(false);
  const [importing, setImporting] = useState(false);
  const [loadingFile, setLoadingFile] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const headers = useMemo(
    () => (parsed ? buildHeaders(parsed.rows, hasHeader) : []),
    [parsed, hasHeader],
  );
  const dataRows = useMemo(
    () => (parsed ? (hasHeader ? parsed.rows.slice(1) : parsed.rows) : []),
    [parsed, hasHeader],
  );
  const exerciseById = useMemo(
    () => new Map((exercises ?? []).map((exercise) => [exercise.id, exercise])),
    [exercises],
  );
  const exerciseIndex = useMemo(
    () => buildExerciseMatchIndex(exercises ?? []),
    [exercises],
  );

  const canAnalyze =
    (mapping.date !== null || mapping.startTime !== null) &&
    (mapping.exercise !== null || mapping.exerciseId !== null) &&
    mapping.reps !== null;

  const analysis = useMemo<ImportAnalysis | null>(() => {
    if (!parsed || !canAnalyze) return null;
    return analyzeCsv(
      dataRows,
      mapping,
      new Set((exercises ?? []).map((exercise) => exercise.id)),
      hasHeader ? 2 : 1,
    );
  }, [parsed, dataRows, mapping, canAnalyze, exercises, hasHeader]);

  useEffect(() => {
    if (!analysis) return;
    setChoices((previous) => {
      let changed = false;
      const next = { ...previous };
      for (const item of analysis.exerciseNames) {
        if (next[item.key] !== undefined) continue;
        const match = autoMatchExercise(item.name, exerciseIndex);
        if (match) {
          next[item.key] = match;
          changed = true;
        }
      }
      return changed ? next : previous;
    });
  }, [analysis, exerciseIndex]);

  const nameItems = analysis?.exerciseNames ?? [];
  const isExerciseChoice = (choice: ExerciseChoice | undefined): choice is string =>
    Boolean(choice && choice !== 'skip' && exerciseById.has(choice));
  const matchedCount = nameItems.filter((item) => isExerciseChoice(choices[item.key])).length;
  const skippedCount = nameItems.filter((item) => choices[item.key] === 'skip').length;
  const unmatchedItems = nameItems.filter(
    (item) => !isExerciseChoice(choices[item.key]) && choices[item.key] !== 'skip',
  );
  const ambiguousKeys = new Set(
    unmatchedItems
      .filter((item) => findExerciseMatches(item.name, exerciseIndex).length > 1)
      .map((item) => item.key),
  );
  const showUnmatched = onlyUnmatched && unmatchedItems.length > 0;
  const visibleNames = showUnmatched ? unmatchedItems : nameItems;

  useEffect(() => {
    if (onlyUnmatched && !unmatchedItems.length) setOnlyUnmatched(false);
  }, [onlyUnmatched, unmatchedItems.length]);

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [step]);

  const finalData = useMemo<ImportBuildResult | null>(
    () => (analysis ? buildImportWorkouts(analysis, choices) : null),
    [analysis, choices],
  );
  const skippedRows = (analysis?.errors.length ?? 0) + (finalData?.skippedRows ?? 0);

  const stepNumber = step === 'columns' ? 1 : step === 'exercises' ? 2 : step === 'preview' ? 3 : 0;

  const resetToFile = () => {
    setStep('file');
    setParsed(null);
    setFileName('');
    setMapping(emptyColumnMapping());
    setChoices({});
    setOnlyUnmatched(false);
    if (inputRef.current) inputRef.current.value = '';
  };

  const applyParsed = (result: CsvParseResult, name: string) => {
    const withHeader = looksLikeHeader(result.rows[0] ?? []);
    setParsed(result);
    setFileName(name);
    setHasHeader(withHeader);
    setMapping(guessColumnMapping(buildHeaders(result.rows, withHeader)));
    setChoices({});
    setOnlyUnmatched(false);
    setStep('columns');
  };

  const handleFile = async (file?: File) => {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      toast.error(t('import.fileTooLarge'));
      return;
    }

    setLoadingFile(true);
    try {
      const text = await readCsvFile(file);
      const result = parseCsv(text);
      if (!result.rows.length) throw new Error(t('import.emptyFile'));
      applyParsed(result, file.name);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('import.readError'));
    } finally {
      setLoadingFile(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  const handleHeaderToggle = (next: boolean) => {
    if (!parsed) return;
    setHasHeader(next);
    setMapping(guessColumnMapping(buildHeaders(parsed.rows, next)));
    setChoices({});
  };

  const goBack = () => {
    if (step === 'columns') {
      resetToFile();
    } else if (step === 'exercises') {
      setStep('columns');
    } else if (step === 'preview') {
      setStep(nameItems.length ? 'exercises' : 'columns');
    }
  };

  const goToExercises = () => {
    if (!analysis) return;
    if (!analysis.workouts.length) {
      toast.error(t('import.noWorkouts'));
      return;
    }
    setStep(analysis.exerciseNames.length ? 'exercises' : 'preview');
  };

  const setFieldMapping = (field: ImportField, index: number | null) => {
    setMapping((previous) => ({ ...previous, [field]: index }));
  };

  const openPicker = (item: ImportExerciseName) => {
    setPicker({ key: item.key, name: item.name, count: rowCountLabel(item) });
  };

  const handlePick = (exercise: Exercise) => {
    if (!picker) return;
    setChoices((previous) => ({ ...previous, [picker.key]: exercise.id }));
    setPicker(null);
  };

  const toggleSkip = (item: ImportExerciseName) => {
    setChoices((previous) => {
      const next = { ...previous };
      if (next[item.key] === 'skip') {
        const match = autoMatchExercise(item.name, exerciseIndex);
        if (match) next[item.key] = match;
        else delete next[item.key];
      } else {
        next[item.key] = 'skip';
      }
      return next;
    });
  };

  const handleImport = async () => {
    if (!finalData || !finalData.workouts.length || importing) return;
    setImporting(true);
    try {
      const result = await importWorkouts(finalData.workouts);
      toast.success(
        t('import.done', { count: result.workouts }),
      );
      navigate('/history');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : t('import.error'));
    } finally {
      setImporting(false);
    }
  };

  const mainFields = IMPORT_FIELDS.filter((field) => !field.advanced);
  const advancedFields = IMPORT_FIELDS.filter((field) => field.advanced);
  const workoutsCount = finalData?.workouts.length ?? 0;

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-2">
        {step === 'file' ? (
          <Link
            to="/settings"
            aria-label={t("common.back")}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
          >
            <ChevronLeft size={20} />
          </Link>
        ) : (
          <button
            type="button"
            onClick={goBack}
            aria-label={t("common.back")}
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl text-quiet transition-colors hover:bg-ink/5 hover:text-ink"
          >
            <ChevronLeft size={20} />
          </button>
        )}
        <div className="min-w-0">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-quiet">
            {step === 'file' ? t('import.settingsKicker') : t('import.stepOf', { current: stepNumber })}
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">{t(STEP_TITLES[step])}</h1>
        </div>
      </div>

      {step !== 'file' ? (
        <div className="flex gap-1.5">
          {[1, 2, 3].map((value) => (
            <span
              key={value}
              className={cn(
                'h-1 flex-1 rounded-full transition-colors',
                value <= stepNumber ? 'bg-brand' : 'bg-line',
              )}
            />
          ))}
        </div>
      ) : null}

      {step === 'file' ? (
        <div className="space-y-4">
          <p className="text-sm leading-relaxed text-quiet">
            {t('import.fileDescription')}
          </p>
          <label
            onDragOver={(event) => {
              event.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragOver(false);
              void handleFile(event.dataTransfer.files?.[0]);
            }}
            className={cn(
              'flex cursor-pointer flex-col items-center rounded-2xl border border-dashed px-6 py-10 text-center transition-colors',
              dragOver
                ? 'border-brand bg-brand/5'
                : 'border-line bg-panel/40 hover:border-line-strong',
            )}
          >
            <input
              ref={inputRef}
              type="file"
              accept=".csv,text/csv,text/plain"
              className="sr-only"
              onChange={(event) => void handleFile(event.target.files?.[0])}
            />
            <span className="grid h-14 w-14 place-items-center rounded-2xl bg-brand/10 text-brand">
              {loadingFile ? (
                <Loader2 size={24} className="animate-spin" />
              ) : (
                <FileSpreadsheet size={24} />
              )}
            </span>
            <span className="mt-3 text-sm font-semibold">
              {loadingFile ? t('import.reading') : t('import.chooseFile')}
            </span>
            <span className="mt-1 text-xs text-quiet">{t('import.orDrop')}</span>
          </label>
        </div>
      ) : null}

      {step === 'columns' ? (
        <div className="space-y-4">
          <div className="rounded-2xl border border-line bg-panel px-4 py-3">
            <label className="flex items-center justify-between gap-3">
              <span className="min-w-0">
                <span className="block text-xs font-medium">{t('import.firstRowHeader')}</span>
                <span className="mt-0.5 block truncate text-[11px] text-quiet">
                  {t('import.fileRows', { file: fileName, count: dataRows.length })}
                </span>
              </span>
              <input
                type="checkbox"
                checked={hasHeader}
                onChange={(event) => handleHeaderToggle(event.target.checked)}
                className="size-4 shrink-0 accent-[var(--color-brand)]"
              />
            </label>
          </div>

          <section className="rounded-2xl border border-line bg-panel p-4">
            <h2 className="text-sm font-semibold">{t('import.gymlogFields')}</h2>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {mainFields.map((field) => (
                <ColumnField
                  key={field.key}
                  field={field}
                  headers={headers}
                  value={mapping[field.key]}
                  sample={
                    mapping[field.key] !== null
                      ? dataRows[0]?.[mapping[field.key] as number]
                      : undefined
                  }
                  onChange={(value) => setFieldMapping(field.key, value)}
                />
              ))}
            </div>

            <details className="mt-4 border-t border-line pt-3">
              <summary className="cursor-pointer select-none text-xs font-medium text-quiet">
                {t('import.advancedFields')}
              </summary>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                {advancedFields.map((field) => (
                  <ColumnField
                    key={field.key}
                    field={field}
                    headers={headers}
                    value={mapping[field.key]}
                    sample={
                      mapping[field.key] !== null
                        ? dataRows[0]?.[mapping[field.key] as number]
                        : undefined
                    }
                    onChange={(value) => setFieldMapping(field.key, value)}
                  />
                ))}
              </div>
            </details>
          </section>

          {analysis ? (
            <div className="rounded-xl border border-line bg-panel px-3.5 py-3">
              <div className="flex items-center justify-between gap-3">
                <span className="text-xs text-quiet">{t('import.recognized')}</span>
                <span className="text-xs font-semibold tnum">
                  {t('import.recognizedValue', {
                    workouts: t('common.workouts', { count: analysis.workouts.length }),
                    sets: t('common.sets', { count: analysis.setRows }),
                  })}
                </span>
              </div>
              {analysis.errors.length ? (
                <p className="mt-1 text-[11px] text-warn">
                  {t('import.errorsCount', { count: analysis.errors.length })}
                </p>
              ) : null}
            </div>
          ) : (
            <p className="px-1 text-xs text-quiet">
              {t('import.pickFields')}
            </p>
          )}

          <Button
            size="lg"
            className="w-full"
            onClick={goToExercises}
            disabled={!analysis || !analysis.workouts.length}
          >
            {t('import.next')}
            <ArrowRight size={17} />
          </Button>
        </div>
      ) : null}

      {step === 'exercises' ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-quiet">
              {t('import.matched', {
                matched: matchedCount,
                total: nameItems.length,
                suffix: skippedCount ? t('import.skippedSuffix', { count: skippedCount }) : '',
              })}
            </p>
            {unmatchedItems.length ? (
              <div className="flex gap-1.5">
                <button
                  type="button"
                  onClick={() => setOnlyUnmatched(false)}
                  aria-pressed={!showUnmatched}
                  className={cn(
                    'h-7 rounded-full border px-2.5 text-[11px] font-medium transition-colors',
                    !showUnmatched
                      ? 'border-brand bg-brand text-brand-ink'
                      : 'border-line bg-panel-2 text-quiet hover:text-ink',
                  )}
                >
                  {t('import.allTab')}
                </button>
                <button
                  type="button"
                  onClick={() => setOnlyUnmatched(true)}
                  aria-pressed={showUnmatched}
                  className={cn(
                    'h-7 rounded-full border px-2.5 text-[11px] font-medium transition-colors',
                    showUnmatched
                      ? 'border-brand bg-brand text-brand-ink'
                      : 'border-line bg-panel-2 text-quiet hover:text-ink',
                  )}
                >
                  {t('import.unmatchedTab', { count: unmatchedItems.length })}
                </button>
              </div>
            ) : null}
          </div>

          {nameItems.length === 0 ? (
            <div className="flex items-center gap-3 rounded-2xl border border-brand/25 bg-brand/5 px-4 py-4">
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-brand/15 text-brand">
                <Check size={17} />
              </span>
              <p className="text-sm font-medium">{t('import.allById')}</p>
            </div>
          ) : visibleNames.length === 0 ? (
            <div className="flex items-center gap-3 rounded-2xl border border-brand/25 bg-brand/5 px-4 py-4">
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-brand/15 text-brand">
                <Check size={17} />
              </span>
              <p className="text-sm font-medium">{t('import.allMatched')}</p>
            </div>
          ) : (
            <div className="space-y-2.5">
              {visibleNames.map((item) => {
                const choice = choices[item.key];
                const skipped = choice === 'skip';
                const exercise =
                  choice && choice !== 'skip' ? exerciseById.get(choice) : undefined;
                return (
                  <div
                    key={item.key}
                    className={cn(
                      'rounded-2xl border p-3',
                      skipped
                        ? 'border-line bg-panel/50'
                        : exercise
                          ? 'border-line bg-panel'
                          : 'border-warn/25 bg-warn/5',
                    )}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold">{item.name}</p>
                        <p className="mt-0.5 text-[11px] text-quiet">{rowCountLabel(item)}</p>
                      </div>
                      <span
                        className={cn(
                          'shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold',
                          skipped
                            ? 'bg-ink/5 text-quiet'
                            : exercise
                              ? 'bg-brand/10 text-brand'
                              : 'bg-warn/10 text-warn',
                        )}
                      >
                        {skipped
                          ? t('import.skipped')
                          : exercise
                            ? t('import.matchedBadge')
                            : ambiguousKeys.has(item.key)
                              ? t('import.ambiguous')
                              : t('import.notFound')}
                      </span>
                    </div>

                    {!skipped ? (
                      exercise ? (
                        <button
                          type="button"
                          onClick={() => openPicker(item)}
                          className="mt-2.5 flex w-full items-center gap-2.5 rounded-xl border border-line bg-panel-2/60 p-2 text-left transition-colors hover:border-line-strong"
                        >
                          <ExerciseThumb
                            exercise={exercise}
                            className="h-10 w-10 rounded-lg"
                            iconSize={16}
                          />
                          <span className="min-w-0 flex-1">
                            <span className="block truncate text-[13px] font-semibold">
                              {exerciseDisplayName(exercise)}
                            </span>
                            <span className="block truncate text-[11px] text-quiet">
                              {exerciseMeta(exercise)}
                            </span>
                          </span>
                          <Pencil size={13} className="shrink-0 text-quiet" />
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() => openPicker(item)}
                          className="mt-2.5 flex w-full items-center justify-center gap-2 rounded-xl border border-dashed border-warn/40 bg-warn/5 py-2.5 text-xs font-semibold text-warn transition-colors hover:bg-warn/10"
                        >
                          <Search size={14} />
                          {t('import.chooseExercise')}
                        </button>
                      )
                    ) : (
                      <p className="mt-2 text-[11px] text-quiet">
{t('import.skippedHint')}
                      </p>
                    )}

                    <div className="mt-1.5 flex justify-end">
                      <button
                        type="button"
                        onClick={() => toggleSkip(item)}
                        className="inline-flex items-center gap-1 text-[11px] font-medium text-quiet transition-colors hover:text-ink"
                      >
                        {skipped ? <RotateCcw size={12} /> : <SkipForward size={12} />}
                        {skipped ? t('import.restore') : t('import.skip')}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {unmatchedItems.length ? (
            <p className="text-center text-[11px] text-quiet">
{t('import.leftToChoose', { count: unmatchedItems.length })}
            </p>
          ) : null}

          <Button
            size="lg"
            className="w-full"
            onClick={() => setStep('preview')}
            disabled={unmatchedItems.length > 0 || !analysis}
          >
            {t('import.next')}
            <ArrowRight size={17} />
          </Button>
        </div>
      ) : null}

      {step === 'preview' && finalData ? (
        <div className="space-y-4">
          <section className="grid grid-cols-2 gap-2">
            <div className="rounded-2xl border border-line bg-panel px-3.5 py-3">
              <p className="text-xl font-semibold leading-none tracking-tight tnum">
                {finalData.workouts.length}
              </p>
              <p className="mt-1 text-[11px] text-quiet">
                {t('common.workouts', { count: finalData.workouts.length })}
              </p>
            </div>
            <div className="rounded-2xl border border-line bg-panel px-3.5 py-3">
              <p className="text-xl font-semibold leading-none tracking-tight tnum">
                {finalData.exerciseCount}
              </p>
              <p className="mt-1 text-[11px] text-quiet">
                {t('common.exercises', { count: finalData.exerciseCount })}
              </p>
            </div>
            <div className="rounded-2xl border border-line bg-panel px-3.5 py-3">
              <p className="text-xl font-semibold leading-none tracking-tight tnum">
                {finalData.setCount}
              </p>
              <p className="mt-1 text-[11px] text-quiet">
                {t('common.sets', { count: finalData.setCount })}
              </p>
            </div>
            <div className="rounded-2xl border border-line bg-panel px-3.5 py-3">
              <p
                className={cn(
                  'text-xl font-semibold leading-none tracking-tight tnum',
                  skippedRows > 0 && 'text-warn',
                )}
              >
                {skippedRows}
              </p>
              <p className="mt-1 text-[11px] text-quiet">{t('import.skippedCount')}</p>
            </div>
          </section>

          {analysis && analysis.errors.length ? (
            <details className="rounded-2xl border border-warn/25 bg-warn/5 px-3.5 py-3">
              <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-warn">
                <AlertTriangle size={13} />
                {t('import.errorsTitle', { count: analysis.errors.length })}
              </summary>
              <ul className="mt-2 space-y-1.5">
                {analysis.errors.slice(0, 8).map((error) => (
                  <li key={error.row} className="flex gap-2 text-[11px] leading-relaxed text-quiet">
                    <span className="shrink-0 tnum text-warn">{t('import.row', { row: error.row })}</span>
                    <span>{error.reason}</span>
                  </li>
                ))}
              </ul>
              {analysis.errors.length > 8 ? (
                <p className="mt-1.5 text-[11px] text-quiet">
                  {t('import.andMore', { count: analysis.errors.length - 8 })}
                </p>
              ) : null}
            </details>
          ) : null}

          <section className="overflow-hidden rounded-2xl border border-line bg-panel">
            <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
              <h2 className="text-sm font-semibold">{t('import.whatWillBeAdded')}</h2>
              <span className="text-[11px] text-quiet tnum">
                {t('common.workouts', { count: workoutsCount })}
              </span>
            </div>
            <div className="divide-y divide-line/60">
              {finalData.workouts.slice(0, 8).map((workout, workoutIndex) => {
                const timeLabel = workoutTimeLabel(workout);
                return (
                  <div
                    key={`${workout.date}-${workout.startTime ?? ''}-${workoutIndex}`}
                    className="px-4 py-3"
                  >
                    <p className="text-[13px] font-semibold">
                      {formatDate(dateKeyToTs(workout.date), 'long')}
                      {timeLabel ? <span className="text-quiet">, {timeLabel}</span> : null}
                    </p>
                    <div className="mt-1.5 space-y-1">
                      {workout.exercises.length ? (
                        workout.exercises.map((exercise) => {
                          const source = exerciseById.get(exercise.exerciseId);
                          return (
                            <div
                              key={exercise.exerciseId}
                              className="flex items-baseline justify-between gap-3 text-xs"
                            >
                              <span className="min-w-0 truncate">
                                {source ? exerciseDisplayName(source) : t('import.workoutFallback')}
                              </span>
                              <span className="shrink-0 text-[11px] text-quiet tnum">
                                {exercise.sets.length
                                  ? setsPreview(exercise.sets)
                                  : t('import.noSets')}
                              </span>
                            </div>
                          );
                        })
                      ) : (
                        <p className="text-[11px] text-quiet">{t('import.noExercises')}</p>
                      )}
                    </div>
                    {workout.note ? (
                      <p className="mt-1.5 line-clamp-2 whitespace-pre-line text-[11px] leading-relaxed text-quiet">
                        {workout.note}
                      </p>
                    ) : null}
                  </div>
                );
              })}
            </div>
            {finalData.workouts.length > 8 ? (
              <p className="border-t border-line/60 px-4 py-2.5 text-center text-[11px] text-quiet">
                {t('import.moreWorkouts', { count: finalData.workouts.length - 8 })}
              </p>
            ) : null}
          </section>

          {workoutsCount ? (
            <p className="text-center text-[11px] text-quiet">
              {t('import.addedToCurrent')}
            </p>
          ) : (
            <p className="text-center text-xs text-warn">{t('import.nothingToImport')}</p>
          )}

          <Button
            size="lg"
            className="w-full"
            onClick={handleImport}
            disabled={importing || !workoutsCount}
          >
            {importing ? (
              <Loader2 size={17} className="animate-spin" />
            ) : (
              <Upload size={17} />
            )}
            {importing
              ? t('import.importing')
              : t('import.importButton', { count: workoutsCount })}
          </Button>
        </div>
      ) : null}

      <ExercisePicker
        open={Boolean(picker)}
        onClose={() => setPicker(null)}
        onPick={handlePick}
        title={t('import.matchExerciseTitle')}
        subtitle={picker ? `${picker.name} · ${picker.count}` : undefined}
        initialQuery={picker?.name ?? ''}
      />
    </div>
  );
}

interface ColumnFieldProps {
  field: ImportFieldDefinition;
  headers: string[];
  value: number | null;
  sample?: string;
  onChange: (value: number | null) => void;
}

function ColumnField({ field, headers, value, sample, onChange }: ColumnFieldProps) {
  return (
    <label className="block min-w-0">
      <span className="flex items-center gap-1 text-xs font-medium">
        {t(field.labelKey)}
        {field.required ? <span className="text-danger">*</span> : null}
      </span>
      {field.hintKey ? (
        <span className="mt-0.5 block text-[10px] leading-relaxed text-quiet">
          {t(field.hintKey)}
        </span>
      ) : null}
      <select
        value={value === null ? '' : String(value)}
        onChange={(event) =>
          onChange(event.target.value === '' ? null : Number(event.target.value))
        }
        className="mt-1.5 h-10 w-full rounded-lg border border-line bg-panel-2 px-2.5 text-xs text-ink outline-none focus:border-line-strong"
      >
        <option value="">{t('import.doNotUse')}</option>
        {headers.map((header, index) => (
          <option key={`${header}-${index}`} value={index}>
            {index + 1}. {header}
          </option>
        ))}
      </select>
      {sample?.trim() ? (
        <span className="mt-1 block truncate text-[10px] text-quiet">{t('import.example', { sample: sample.trim() })}</span>
      ) : null}
    </label>
  );
}
