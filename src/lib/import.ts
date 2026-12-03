import type { Exercise, WorkoutImport, WorkoutImportExercise } from './types';
import type { MessageKey } from './i18n/messages';
import { t } from './i18n';
import { parseDateCell, parseIntegerCell, parseNumberCell, parseTimeCell, stripCsvCell } from './csv';

export type ImportField =
  | 'date'
  | 'startTime'
  | 'endTime'
  | 'exercise'
  | 'exerciseId'
  | 'setNumber'
  | 'weight'
  | 'reps'
  | 'note'
  | 'workout'
  | 'workoutId';

export type ColumnMapping = Record<ImportField, number | null>;

export interface ImportFieldDefinition {
  key: ImportField;
  labelKey: MessageKey;
  hintKey?: MessageKey;
  required?: boolean;
  advanced?: boolean;
}

export const IMPORT_FIELDS: ImportFieldDefinition[] = [
  { key: 'date', labelKey: 'import.field.date', required: true },
  { key: 'exercise', labelKey: 'import.field.exercise', required: true },
  { key: 'reps', labelKey: 'import.field.reps', required: true },
  { key: 'weight', labelKey: 'import.field.weight', hintKey: 'import.field.weightHint' },
  {
    key: 'startTime',
    labelKey: 'import.field.startTime',
    hintKey: 'import.field.startTimeHint',
  },
  { key: 'endTime', labelKey: 'import.field.endTime' },
  { key: 'setNumber', labelKey: 'import.field.setNumber' },
  { key: 'note', labelKey: 'import.field.note' },
  {
    key: 'workout',
    labelKey: 'import.field.workout',
    hintKey: 'import.field.workoutHint',
    advanced: true,
  },
  {
    key: 'exerciseId',
    labelKey: 'import.field.exerciseId',
    hintKey: 'import.field.exerciseIdHint',
    advanced: true,
  },
  {
    key: 'workoutId',
    labelKey: 'import.field.workoutId',
    hintKey: 'import.field.workoutIdHint',
    advanced: true,
  },
];

export function emptyColumnMapping(): ColumnMapping {
  return {
    date: null,
    startTime: null,
    endTime: null,
    exercise: null,
    exerciseId: null,
    setNumber: null,
    weight: null,
    reps: null,
    note: null,
    workout: null,
    workoutId: null,
  };
}

function normalizeHeader(value: string) {
  return value
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/[_-]+/g, ' ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/\s+/g, ' ');
}

function detectField(rawHeader: string): ImportField | null {
  const header = normalizeHeader(rawHeader);
  if (!header) return null;

  if (
    header.includes('exercise id') ||
    header.includes('exercise code') ||
    header.includes('id упражнения') ||
    header.includes('код упражнения')
  ) {
    return 'exerciseId';
  }
  if (header.includes('workout id') || header.includes('id тренировки')) return 'workoutId';
  if (
    header.includes('start time') ||
    header.includes('время начала') ||
    header === 'start' ||
    header === 'начало' ||
    header === 'время'
  ) {
    return 'startTime';
  }
  if (
    header.includes('end time') ||
    header.includes('время окончания') ||
    header.includes('finish') ||
    header === 'end' ||
    header === 'конец' ||
    header === 'окончание'
  ) {
    return 'endTime';
  }
  if (
    header.includes('date') ||
    header.includes('дата') ||
    header === 'день' ||
    header === 'when'
  ) {
    return 'date';
  }
  if (header.includes('exercise') || header.includes('упражнени')) return 'exercise';
  if (
    header.includes('workout') ||
    header.includes('тренировк') ||
    header === 'title' ||
    header === 'название'
  ) {
    return 'workout';
  }
  if (
    header.includes('set order') ||
    header.includes('set number') ||
    header.includes('set index') ||
    header.includes('подход') ||
    header === 'set'
  ) {
    return 'setNumber';
  }
  if (header.includes('weight') || header.includes('вес')) return 'weight';
  if (
    header.includes('reps') ||
    header.includes('rep ') ||
    header === 'rep' ||
    header.includes('repetitions') ||
    header.includes('повтор')
  ) {
    return 'reps';
  }
  if (
    header.includes('notes') ||
    header.includes('note') ||
    header.includes('заметк') ||
    header.includes('коммент') ||
    header.includes('description') ||
    header.includes('описание')
  ) {
    return 'note';
  }
  if (header === 'name') return 'exercise';
  return null;
}

export function looksLikeHeader(row: string[]) {
  return row.some((cell) => detectField(cell) !== null);
}

export function guessColumnMapping(headers: string[]): ColumnMapping {
  const mapping = emptyColumnMapping();
  headers.forEach((header, index) => {
    const field = detectField(header);
    if (field && mapping[field] === null) mapping[field] = index;
  });
  if (mapping.date === null && mapping.startTime !== null) {
    mapping.date = mapping.startTime;
  }
  return mapping;
}

export function normalizeExerciseName(value: string) {
  return value
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/\s+/g, ' ');
}

function exerciseNameVariants(value: string) {
  const full = normalizeExerciseName(value);
  return full ? [full] : [];
}

export type ExerciseMatchIndex = Map<string, string[]>;

export function buildExerciseMatchIndex(exercises: Exercise[]): ExerciseMatchIndex {
  const index: ExerciseMatchIndex = new Map();
  for (const exercise of exercises) {
    for (const value of [exercise.name, exercise.nameRu, exercise.aliasRu]) {
      if (!value) continue;
      for (const variant of exerciseNameVariants(value)) {
        const ids = index.get(variant) ?? [];
        if (!ids.includes(exercise.id)) ids.push(exercise.id);
        index.set(variant, ids);
      }
    }
  }
  return index;
}

export function findExerciseMatches(name: string, index: ExerciseMatchIndex) {
  const ids = new Set<string>();
  for (const variant of exerciseNameVariants(name)) {
    for (const id of index.get(variant) ?? []) ids.add(id);
  }
  return [...ids];
}

export function autoMatchExercise(name: string, index: ExerciseMatchIndex) {
  const matches = findExerciseMatches(name, index);
  return matches.length === 1 ? matches[0] : undefined;
}

export interface ImportSetRow {
  row: number;
  setNumber?: number;
  weight: number;
  reps: number;
}

export interface ImportExerciseGroup {
  key: string;
  name: string;
  exerciseId?: string;
  rows: ImportSetRow[];
  rowCount: number;
}

export interface ImportWorkoutGroup {
  key: string;
  date: string;
  startTime?: string;
  endTime?: string;
  note?: string;
  hasWorkoutRow: boolean;
  exercises: ImportExerciseGroup[];
}

export interface ImportRowError {
  row: number;
  reason: string;
  cells: string[];
}

export interface ImportExerciseName {
  key: string;
  name: string;
  rowCount: number;
  setCount: number;
}

export interface ImportAnalysis {
  workouts: ImportWorkoutGroup[];
  exerciseNames: ImportExerciseName[];
  errors: ImportRowError[];
  totalRows: number;
  validRows: number;
  idRows: number;
  setRows: number;
}

interface TempWorkout {
  key: string;
  date: string;
  startTime?: string;
  endTime?: string;
  notes: string[];
  hasWorkoutRow: boolean;
  exercises: ImportExerciseGroup[];
  order: number;
}

export function analyzeCsv(
  rows: string[][],
  mapping: ColumnMapping,
  knownExerciseIds: Set<string> = new Set(),
  firstRowNumber = 1,
): ImportAnalysis {
  const workouts = new Map<string, TempWorkout>();
  const names = new Map<string, ImportExerciseName>();
  const errors: ImportRowError[] = [];
  let validRows = 0;
  let idRows = 0;
  let setRows = 0;

  const read = (cells: string[], field: ImportField) => {
    const index = mapping[field];
    if (index === null) return '';
    return stripCsvCell((cells[index] ?? '').trim());
  };

  const getWorkout = (key: string, date: string, startTime?: string, endTime?: string) => {
    let group = workouts.get(key);
    if (!group) {
      group = {
        key,
        date,
        startTime,
        endTime,
        notes: [],
        hasWorkoutRow: false,
        exercises: [],
        order: workouts.size,
      };
      workouts.set(key, group);
    } else {
      group.startTime ??= startTime;
      group.endTime ??= endTime;
    }
    return group;
  };

  const getExercise = (
    group: TempWorkout,
    key: string,
    name: string,
    exerciseId?: string,
  ) => {
    let exercise = group.exercises.find((item) => item.key === key);
    if (!exercise) {
      exercise = { key, name, exerciseId, rows: [], rowCount: 0 };
      group.exercises.push(exercise);
    }
    return exercise;
  };

  const recordName = (nameKey: string, name: string, hasSet: boolean) => {
    const existing = names.get(nameKey);
    if (existing) {
      existing.rowCount += 1;
      if (hasSet) existing.setCount += 1;
      return;
    }
    names.set(nameKey, {
      key: nameKey,
      name,
      rowCount: 1,
      setCount: hasSet ? 1 : 0,
    });
  };

  rows.forEach((cells, index) => {
    const rowNumber = firstRowNumber + index;
    const parsedDate = parseDateCell(read(cells, 'date') || read(cells, 'startTime'));
    if (!parsedDate) {
      errors.push({ row: rowNumber, reason: t('import.reason.badDate'), cells });
      return;
    }

    const startTime = parseTimeCell(read(cells, 'startTime')) ?? parsedDate.time;
    const endTime = parseTimeCell(read(cells, 'endTime'));
    const rawName = read(cells, 'exercise');
    const rawId = read(cells, 'exerciseId');
    const note = read(cells, 'note');
    const workoutLabel = read(cells, 'workout');
    const workoutId = read(cells, 'workoutId');
    const repsRaw = read(cells, 'reps');
    const weightRaw = read(cells, 'weight');

    const exerciseId = rawId && knownExerciseIds.has(rawId) ? rawId : undefined;
    const normalizedName = rawName ? normalizeExerciseName(rawName) : '';
    const hasExercise = Boolean(exerciseId || normalizedName);

    if (!hasExercise) {
      if (rawId) {
        errors.push({ row: rowNumber, reason: t('import.reason.exerciseIdNotFound'), cells });
        return;
      }
      if (repsRaw || weightRaw) {
        errors.push({ row: rowNumber, reason: t('import.reason.noExercise'), cells });
        return;
      }

      const workoutKey = workoutId
        ? `w:${workoutId}`
        : workoutLabel
          ? `w:${parsedDate.date}|${startTime ?? ''}|${workoutLabel}`
          : `w:${parsedDate.date}|${startTime ?? ''}|${endTime ?? ''}`;
      const group = getWorkout(workoutKey, parsedDate.date, startTime, endTime);
      group.hasWorkoutRow = true;
      if (note) group.notes.push(note);
      validRows += 1;
      return;
    }

    const workoutKey = workoutId
      ? `w:${workoutId}`
      : workoutLabel
        ? `w:${parsedDate.date}|${startTime ?? ''}|${workoutLabel}`
        : `w:${parsedDate.date}|${startTime ?? ''}|${endTime ?? ''}`;
    const group = getWorkout(workoutKey, parsedDate.date, startTime, endTime);
    if (note) group.notes.push(note);

    const exerciseKey = exerciseId ? `id:${exerciseId}` : `name:${normalizedName}`;

    if (!repsRaw && !weightRaw) {
      const exercise = getExercise(
        group,
        exerciseKey,
        rawName || exerciseId || '',
        exerciseId,
      );
      exercise.rowCount += 1;
      validRows += 1;
      if (!exerciseId) recordName(exerciseKey, rawName, false);
      return;
    }

    if (!repsRaw) {
      errors.push({ row: rowNumber, reason: t('import.reason.noReps'), cells });
      return;
    }

    const reps = parseIntegerCell(repsRaw);
    if (reps === undefined) {
      errors.push({ row: rowNumber, reason: t('import.reason.badReps'), cells });
      return;
    }

    let weight = 0;
    if (weightRaw) {
      const bodyweight = /^(bw|body\s*weight|св|свой\s*вес|без\s*веса|[-—–])$/i.test(
        weightRaw.trim(),
      );
      if (!bodyweight) {
        const parsedWeight = parseNumberCell(weightRaw);
        if (parsedWeight === undefined) {
          errors.push({ row: rowNumber, reason: t('import.reason.badWeight'), cells });
          return;
        }
        weight = Math.max(0, parsedWeight);
      }
    }

    const exercise = getExercise(
      group,
      exerciseKey,
      rawName || exerciseId || '',
      exerciseId,
    );
    exercise.rows.push({
      row: rowNumber,
      setNumber: mapping.setNumber === null ? undefined : parseIntegerCell(read(cells, 'setNumber')),
      weight,
      reps,
    });
    exercise.rowCount += 1;
    setRows += 1;
    validRows += 1;
    if (exerciseId) idRows += 1;

    if (!exerciseId) {
      recordName(exerciseKey, rawName, true);
    }
  });

  const sortedWorkouts = [...workouts.values()]
    .filter((group) => group.exercises.length > 0 || group.hasWorkoutRow)
    .sort(
      (a, b) =>
        a.date.localeCompare(b.date) ||
        (a.startTime ?? '').localeCompare(b.startTime ?? '') ||
        a.order - b.order,
    )
    .map((group): ImportWorkoutGroup => {
      const notes = [...new Set(group.notes)];
      return {
        key: group.key,
        date: group.date,
        startTime: group.startTime,
        endTime: group.endTime,
        note: notes.length ? notes.join('\n') : undefined,
        hasWorkoutRow: group.hasWorkoutRow,
        exercises: group.exercises.map((exercise) => {
          const sortedRows = [...exercise.rows];
          if (sortedRows.length && sortedRows.every((row) => row.setNumber !== undefined)) {
            sortedRows.sort(
              (a, b) => (a.setNumber ?? 0) - (b.setNumber ?? 0) || a.row - b.row,
            );
          }
          return { ...exercise, rows: sortedRows };
        }),
      };
    });

  const exerciseNames = [...names.values()].sort(
    (a, b) =>
      b.setCount - a.setCount ||
      b.rowCount - a.rowCount ||
      a.name.localeCompare(b.name),
  );

  return {
    workouts: sortedWorkouts,
    exerciseNames,
    errors,
    totalRows: rows.length,
    validRows,
    idRows,
    setRows,
  };
}

export interface ImportBuildResult {
  workouts: WorkoutImport[];
  setCount: number;
  exerciseCount: number;
  skippedRows: number;
}

export function buildImportWorkouts(
  analysis: ImportAnalysis,
  choices: Record<string, string | 'skip'>,
): ImportBuildResult {
  const workouts: WorkoutImport[] = [];
  let setCount = 0;
  let exerciseCount = 0;
  let skippedRows = 0;

  for (const group of analysis.workouts) {
    const merged = new Map<string, WorkoutImportExercise>();
    let skippedInWorkout = 0;

    for (const exercise of group.exercises) {
      const exerciseId = exercise.exerciseId ?? choices[exercise.key];
      if (!exerciseId || exerciseId === 'skip') {
        skippedInWorkout += exercise.rowCount;
        continue;
      }

      let target = merged.get(exerciseId);
      if (!target) {
        target = { exerciseId, sets: [] };
        merged.set(exerciseId, target);
      }
      for (const row of exercise.rows) {
        target.sets.push({ weight: row.weight, reps: row.reps });
      }
    }

    skippedRows += skippedInWorkout;
    if (merged.size === 0 && !group.hasWorkoutRow) continue;

    const exercises = [...merged.values()];
    const workout: WorkoutImport = {
      date: group.date,
      startTime: group.startTime,
      endTime: group.endTime,
      note: group.note,
      exercises,
    };
    workouts.push(workout);
    exerciseCount += exercises.length;
    setCount += exercises.reduce((sum, exercise) => sum + exercise.sets.length, 0);
  }

  return { workouts, setCount, exerciseCount, skippedRows };
}
