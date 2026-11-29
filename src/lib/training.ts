import { exerciseDisplayName } from './labels';
import {
  MUSCLE_GROUPS,
  resolveExerciseMuscleGroup,
  secondaryMuscleGroups,
} from './muscles';
import type {
  Exercise,
  MuscleGroupId,
  UserProfile,
  Workout,
  WorkoutSet,
} from './types';
import {
  dateKeyToTs,
  formatNumber,
  formatWeight,
  plural,
  toDateKey,
  todayKey,
  workoutTimestamp,
} from './utils';

const DAY_MS = 86_400_000;
const ANALYSIS_WINDOW_DAYS = 28;
const SECONDARY_SET_FACTOR = 0.35;
const RECOVERY_HOURS = 48;

const SETS_PER_SESSION: Record<UserProfile['experience'], number> = {
  beginner: 14,
  intermediate: 16,
  advanced: 18,
};

const EXPERIENCE_MULTIPLIER: Record<UserProfile['experience'], number> = {
  beginner: 0.75,
  intermediate: 1,
  advanced: 1.2,
};

const GOAL_ADJUSTMENT: Record<UserProfile['goal'], number> = {
  gain: 1,
  maintain: 0,
  lean: -1,
};

export const EXPERIENCE_LABELS: Record<UserProfile['experience'], string> = {
  beginner: 'Новичок',
  intermediate: 'Средний',
  advanced: 'Опытный',
};

export const GOAL_LABELS: Record<UserProfile['goal'], string> = {
  gain: 'Набор массы',
  maintain: 'Поддержание',
  lean: 'Жиросжигание',
};

export type MuscleStatus = 'none' | 'recover' | 'overload' | 'lagging' | 'due' | 'ontrack';

export type MuscleLevel = 'none' | 'start' | 'base' | 'working' | 'good' | 'strong';

export type Trend = 'up' | 'flat' | 'down';

export type ExerciseSignal = 'increase' | 'reps' | 'hold' | 'deload';

export const MUSCLE_LEVEL_LABELS: Record<MuscleLevel, string> = {
  none: 'Нет данных',
  start: 'Старт',
  base: 'База',
  working: 'Рабочий',
  good: 'Хороший',
  strong: 'Сильный',
};

export const MUSCLE_STATUS_META: Record<
  MuscleStatus,
  { label: string; tone: 'brand' | 'warn' | 'danger' | 'quiet' }
> = {
  none: { label: 'Нет данных', tone: 'quiet' },
  recover: { label: 'Восстановление', tone: 'quiet' },
  overload: { label: 'Много объёма', tone: 'danger' },
  lagging: { label: 'Мало нагрузки', tone: 'warn' },
  due: { label: 'Пора вернуть', tone: 'warn' },
  ontrack: { label: 'В норме', tone: 'brand' },
};

export const TREND_LABELS: Record<Trend, string> = {
  up: 'Растёт',
  flat: 'Держится',
  down: 'Проседает',
};

export interface ExerciseInsight {
  exerciseId: string;
  name: string;
  lastWeight: number;
  lastReps: number;
  lastTs: number;
  lastDateLabel: string;
  lastSetLabel: string;
  signal: ExerciseSignal;
  signalLabel: string;
  suggestion: string;
  nextWeight?: number;
  increment?: number;
  relativeToBodyweight?: number;
  trend: Trend;
  recentSets: number;
}

export interface MuscleInsight {
  id: MuscleGroupId;
  label: string;
  hint: string;
  score: number;
  level: MuscleLevel;
  levelLabel: string;
  status: MuscleStatus;
  statusLabel: string;
  statusTone: 'brand' | 'warn' | 'danger' | 'quiet';
  weeklySets: number;
  targetSets: number;
  growthTarget: number;
  maintenanceTarget: number;
  targetKind: 'growth' | 'maintenance';
  weeklyFrequency: number;
  lastTs: number | null;
  daysSince: number | null;
  lastLabel: string;
  lastSessionSets: number;
  trend: Trend;
  isFocus: boolean;
  actions: string[];
  exercises: ExerciseInsight[];
  priority: number;
  hasData: boolean;
}

export type NextSessionKind = 'start' | 'choose-focus' | 'train' | 'rest';

export interface NextSession {
  kind: NextSessionKind;
  title: string;
  description: string;
  groups: MuscleInsight[];
}

export type PlanActionKind = 'focus' | 'increase' | 'volume' | 'rest' | 'hold';

export interface PlanAction {
  kind: PlanActionKind;
  title: string;
  detail: string;
  muscleId?: MuscleGroupId;
  exerciseId?: string;
}

export interface TrainingPlan {
  groups: MuscleInsight[];
  focusGroups: MuscleInsight[];
  suggestedFocus: MuscleInsight[];
  nextSession: NextSession;
  actions: PlanAction[];
  hasData: boolean;
  hasFocus: boolean;
  weeklyBudget: number;
}

interface StimulusEntry {
  group: MuscleGroupId;
  date: string;
  ts: number;
  exerciseId: string;
  weight: number;
  reps: number;
  factor: number;
}

interface DatedSet {
  set: WorkoutSet;
  workout: Workout;
  date: string;
  ts: number;
}

interface SessionTop {
  date: string;
  ts: number;
  weight: number;
  reps: number;
  e1rm: number;
}

interface IncreaseOpportunity {
  groupId: MuscleGroupId;
  priority: number;
  status: MuscleStatus;
  exercise: ExerciseInsight;
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

function roundToHalf(value: number) {
  return Math.round(value * 2) / 2;
}

function whenLabel(days: number | null) {
  if (days === null) return 'не было';
  if (days <= 0) return 'сегодня';
  if (days === 1) return 'вчера';
  return `${days} ${plural(days, ['день', 'дня', 'дней'])} назад`;
}

function formatGroupList(groups: MuscleInsight[]) {
  const labels = groups.map((group) => group.label.toLocaleLowerCase('ru-RU'));
  if (!labels.length) return '';
  if (labels.length === 1) return labels[0];
  if (labels.length === 2) return `${labels[0]} и ${labels[1]}`;
  return `${labels.slice(0, -1).join(', ')} и ${labels[labels.length - 1]}`;
}

function levelForScore(score: number): MuscleLevel {
  if (score >= 85) return 'strong';
  if (score >= 70) return 'good';
  if (score >= 55) return 'working';
  if (score >= 35) return 'base';
  return 'start';
}

function trendRate(trend: Trend) {
  if (trend === 'up') return 1;
  if (trend === 'down') return 0.15;
  return 0.5;
}

function estimateOneRepMax(weight: number, reps: number) {
  if (weight <= 0) return reps;
  return weight * (1 + reps / 30);
}

function isBarbell(equipment: string) {
  return ['barbell', 'olympic barbell', 'ez barbell', 'smith machine', 'trap bar'].includes(
    equipment,
  );
}

function repThreshold(exercise: Exercise, groupId: MuscleGroupId) {
  const bigGroup = ['chest', 'back', 'shoulders', 'quads', 'hamstrings', 'glutes'].includes(
    groupId,
  );
  if (bigGroup && isBarbell(exercise.equipment)) return 8;
  if (bigGroup && exercise.equipment === 'dumbbell') return 10;
  return 12;
}

function weightIncrement(exercise: Exercise, groupId: MuscleGroupId) {
  if (isBarbell(exercise.equipment)) {
    return ['quads', 'hamstrings', 'glutes', 'calves'].includes(groupId) ? 5 : 2.5;
  }
  if (exercise.equipment === 'dumbbell') return 2;
  if (exercise.equipment === 'kettlebell') return 4;
  return 2.5;
}

function setLabel(weight: number, reps: number) {
  return weight > 0 ? `${formatWeight(weight)} кг × ${reps}` : `Свой вес × ${reps}`;
}

function buildExerciseSignal(
  exercise: Exercise,
  groupId: MuscleGroupId,
  last: SessionTop,
  previous: SessionTop | undefined,
  daysSince: number,
) {
  if (daysSince > 21) {
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: 'Верни упражнение',
      suggestion:
        exercise.equipment === 'assisted'
          ? 'Давно без нагрузки. Верни упражнение с комфортной поддержкой и запасом повторений.'
          : last.weight > 0
            ? `Давно без нагрузки. Верни упражнение с весом на 10–15% ниже прошлого — около ${formatWeight(
                roundToHalf(last.weight * 0.875),
              )} кг.`
            : 'Давно без нагрузки. Верни упражнение с комфортным числом повторений.',
      nextWeight: undefined,
      increment: undefined,
    };
  }

  const threshold = repThreshold(exercise, groupId);
  const enoughReps = last.reps >= threshold;
  const sameWeight = previous ? Math.abs(previous.weight - last.weight) < 0.01 : false;
  const e1rmUp = previous ? last.e1rm > previous.e1rm * 1.02 : false;
  const e1rmDown = previous ? last.e1rm < previous.e1rm * 0.96 : false;

  if (exercise.equipment === 'assisted') {
    if (!enoughReps) {
      return {
        signal: 'reps' as ExerciseSignal,
        signalLabel: 'Добери повторы',
        suggestion: `Добери до ${threshold} повторений, затем уменьшай поддержку.`,
        nextWeight: undefined,
        increment: undefined,
      };
    }
    if (previous && last.reps >= previous.reps) {
      return {
        signal: 'increase' as ExerciseSignal,
        signalLabel: 'Пора усложнить',
        suggestion: 'Стало легко — уменьши поддержку на одну ступень или добавь 1–2 повторения.',
        nextWeight: undefined,
        increment: undefined,
      };
    }
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: 'Держи',
      suggestion: previous
        ? `Закрепи ${last.reps} повт. ещё на одной тренировке, затем уменьшай поддержку.`
        : `Первый замер: ${last.reps} повт. Закрепи результат ещё на одной тренировке.`,
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (last.weight <= 0) {
    if (enoughReps && previous && last.reps >= previous.reps) {
      return {
        signal: 'increase' as ExerciseSignal,
        signalLabel: 'Пора усложнить',
        suggestion: `${last.reps} повт. — можно добавить 1–2 повторения или небольшое отягощение.`,
        nextWeight: undefined,
        increment: undefined,
      };
    }
    if (!enoughReps) {
      return {
        signal: 'reps' as ExerciseSignal,
        signalLabel: 'Добери повторы',
        suggestion: `Добери до ${threshold} повторений, прежде чем усложнять.`,
        nextWeight: undefined,
        increment: undefined,
      };
    }
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: 'Держи',
      suggestion: `Держи ${last.reps} повт. ещё одну тренировку, затем добавляй повторение.`,
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (enoughReps && previous && sameWeight && !e1rmDown) {
    const increment = weightIncrement(exercise, groupId);
    const nextWeight = roundToHalf(last.weight + increment);
    return {
      signal: 'increase' as ExerciseSignal,
      signalLabel: `Пора +${formatWeight(increment)} кг`,
      suggestion: `Верх диапазона закрыт: ${formatWeight(last.weight)} кг × ${last.reps}. Следующий шаг — ${formatWeight(
        nextWeight,
      )} кг.`,
      nextWeight,
      increment,
    };
  }

  if (enoughReps && !previous) {
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: 'Держи',
      suggestion: `Первый замер: ${last.reps} повт. Закрепи вес ещё на одной тренировке.`,
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (enoughReps && e1rmUp && !sameWeight) {
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: 'Закрепи вес',
      suggestion: `Новый вес закрепляется. Ещё одна тренировка с ${last.reps} повт. — и можно двигаться дальше.`,
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (!enoughReps) {
    return {
      signal: 'reps' as ExerciseSignal,
      signalLabel: 'Добери повторы',
      suggestion: `Сейчас ${last.reps} повт. Добери до ${threshold}, прежде чем добавлять вес.`,
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (e1rmDown) {
    return {
      signal: 'deload' as ExerciseSignal,
      signalLabel: 'Снизь вес',
      suggestion: 'Вес просел. Снизь на 5–10% и вернись к чистым повторениям.',
      nextWeight: undefined,
      increment: undefined,
    };
  }

  return {
    signal: 'hold' as ExerciseSignal,
    signalLabel: 'Держи вес',
    suggestion: `Работай с этим весом, пока ${last.reps} повт. не станут стабильными.`,
    nextWeight: undefined,
    increment: undefined,
  };
}

function buildGroupActions(args: {
  status: MuscleStatus;
  isFocus: boolean;
  targetKind: 'growth' | 'maintenance';
  weeklySets: number;
  targetSets: number;
  growthTarget: number;
  lastLabel: string;
  lastSessionSets: number;
  recoveryLeft: number;
  readyExercise?: ExerciseInsight;
}) {
  const {
    status,
    isFocus,
    targetKind,
    weeklySets,
    targetSets,
    growthTarget,
    lastLabel,
    lastSessionSets,
    recoveryLeft,
    readyExercise,
  } = args;
  const actions: string[] = [];
  const gap = Math.max(0, Math.ceil(targetSets - weeklySets));

  if (status === 'none') {
    actions.push('Добавь 2–3 упражнения на эту группу — и помощник начнёт считать нагрузку.');
    if (isFocus) {
      actions.push(`Цель фокуса — ${growthTarget} подх. в неделю. Начни с 3–4 подходов.`);
    }
    return actions;
  }

  if (status === 'recover') {
    actions.push(
      `Нагрузка была ${lastLabel}: ${formatNumber(lastSessionSets)} подх. Дай мышце ещё ~${recoveryLeft} ч.`,
    );
    if (readyExercise) {
      actions.push(
        readyExercise.nextWeight
          ? `После восстановления можно поднять вес в «${readyExercise.name}».`
          : `После восстановления можно усложнить «${readyExercise.name}».`,
      );
    }
    return actions;
  }

  if (status === 'overload') {
    actions.push(
      `За 7 дней ${formatNumber(weeklySets)} подх. — выше рабочего диапазона (${growthTarget}–${Math.round(
        growthTarget * 1.5,
      )}).`,
    );
    actions.push('Убери 2–3 подхода на следующей неделе: больше объёма уже не даёт роста.');
    if (readyExercise) actions.push(`Вес в «${readyExercise.name}» при этом можно повышать.`);
    return actions;
  }

  if (status === 'due') {
    actions.push(`Последняя нагрузка — ${lastLabel}. Пора вернуть группу в тренировку.`);
    actions.push(
      isFocus
        ? `Начни с 3–4 подходов и выйди на ${targetSets} за неделю.`
        : 'Хватит 3–4 подходов, чтобы не терять тонус.',
    );
    return actions;
  }

  if (status === 'lagging') {
    if (isFocus) {
      actions.push(`До цели роста не хватает ${gap} подх./нед. Лучше добрать за 2 тренировки.`);
    } else {
      actions.push(
        `Поддержка проседает: ${formatNumber(weeklySets)} из ${targetSets} подх. Достаточно ${Math.max(
          2,
          targetSets - Math.round(weeklySets),
        )} подх., чтобы не терять.`,
      );
    }
    if (readyExercise) actions.push(`Можно начать с веса: «${readyExercise.name}».`);
    return actions;
  }

  if (readyExercise) {
    actions.push(`Пора добавить вес: «${readyExercise.name}» — ${readyExercise.suggestion}`);
  } else if (targetKind === 'growth') {
    actions.push('Объём в норме — прогрессируй в весе, когда верх диапазона повторений закрыт.');
  } else {
    actions.push(`Поддержка в норме: ${targetSets} подх./нед. пока хватает.`);
  }
  if (isFocus && weeklySets < growthTarget) {
    actions.push(
      `До полной цели роста осталось ${formatNumber(growthTarget - weeklySets)} подх./нед.`,
    );
  }
  return actions;
}

export interface AnalyzeTrainingInput {
  profile: UserProfile;
  exercises: Exercise[];
  workouts: Workout[];
  sets: WorkoutSet[];
  now?: number;
}

export function analyzeTraining({
  profile,
  exercises,
  workouts,
  sets,
  now = Date.now(),
}: AnalyzeTrainingInput): TrainingPlan {
  const today = todayKey();
  const todayTs = dateKeyToTs(today);
  const windowStart = toDateKey(now - ANALYSIS_WINDOW_DAYS * DAY_MS);
  const workoutById = new Map(workouts.map((workout) => [workout.id, workout]));
  const exerciseById = new Map(exercises.map((exercise) => [exercise.id, exercise]));
  const focusSet = new Set(profile.focusGroups);
  const hasFocus = focusSet.size > 0;

  const datedSets: DatedSet[] = [];
  for (const set of sets) {
    if (set.reps <= 0) continue;
    const workout = workoutById.get(set.workoutId);
    if (!workout || workout.date > today) continue;
    datedSets.push({
      set,
      workout,
      date: workout.date,
      ts: workoutTimestamp(workout),
    });
  }

  const exerciseGroup = new Map<string, MuscleGroupId>();
  for (const exercise of exercises) {
    const group = resolveExerciseMuscleGroup(exercise);
    if (group) exerciseGroup.set(exercise.id, group);
  }

  const entriesByGroup = new Map<MuscleGroupId, StimulusEntry[]>(
    MUSCLE_GROUPS.map((group) => [group.id, []]),
  );
  const setsByExercise = new Map<string, DatedSet[]>();
  let earliestWindowDate: string | null = null;

  for (const item of datedSets) {
    const exercise = exerciseById.get(item.set.exerciseId);
    if (!exercise) continue;
    const primary = exerciseGroup.get(exercise.id);
    if (!primary) continue;

    const bucket = setsByExercise.get(exercise.id) ?? [];
    bucket.push(item);
    setsByExercise.set(exercise.id, bucket);

    if (item.date >= windowStart && (!earliestWindowDate || item.date < earliestWindowDate)) {
      earliestWindowDate = item.date;
    }

    const base = {
      date: item.date,
      ts: item.ts,
      exerciseId: exercise.id,
      weight: item.set.weight,
      reps: item.set.reps,
    };
    entriesByGroup.get(primary)?.push({ ...base, group: primary, factor: 1 });
    for (const secondary of secondaryMuscleGroups(exercise, primary)) {
      entriesByGroup.get(secondary)?.push({ ...base, group: secondary, factor: SECONDARY_SET_FACTOR });
    }
  }

  const elapsedDays = earliestWindowDate
    ? Math.round((todayTs - dateKeyToTs(earliestWindowDate)) / DAY_MS) + 1
    : ANALYSIS_WINDOW_DAYS;
  const activeWeeks = Math.min(4, Math.max(1, elapsedDays / 7));

  const growthTargets = new Map<MuscleGroupId, number>();
  const maintenanceTargets = new Map<MuscleGroupId, number>();
  for (const group of MUSCLE_GROUPS) {
    const adjusted = group.growthBase * EXPERIENCE_MULTIPLIER[profile.experience] + GOAL_ADJUSTMENT[profile.goal];
    const growth = clamp(Math.round(adjusted), 4, 24);
    growthTargets.set(group.id, growth);
    maintenanceTargets.set(group.id, clamp(Math.round(growth * 0.45), 2, 10));
  }

  const weeklyBudget = profile.daysPerWeek * SETS_PER_SESSION[profile.experience];
  const targetWeights = MUSCLE_GROUPS.map((group) => ({
    id: group.id,
    weight: hasFocus && focusSet.has(group.id) ? 3 : group.sizeWeight,
  }));
  const totalTargetWeight = targetWeights.reduce((sum, item) => sum + item.weight, 0);
  const targetSetsByGroup = new Map<MuscleGroupId, number>();
  for (const item of targetWeights) {
    const growth = growthTargets.get(item.id) ?? 10;
    const allocated = Math.round((weeklyBudget * item.weight) / totalTargetWeight);
    targetSetsByGroup.set(item.id, clamp(allocated, 2, growth));
  }

  const frequencyTarget =
    profile.daysPerWeek >= 5 ? 2 : profile.daysPerWeek >= 4 ? 1.6 : 1.2;

  const groupInsights: MuscleInsight[] = [];
  const increaseOpportunities: IncreaseOpportunity[] = [];

  for (const definition of MUSCLE_GROUPS) {
    const allEntries = entriesByGroup.get(definition.id) ?? [];
    const windowEntries = allEntries.filter(
      (entry) => entry.date >= windowStart && entry.date <= today,
    );
    const weeklySets = windowEntries.reduce((sum, entry) => sum + entry.factor, 0) / activeWeeks;
    const sessionDates = new Map<string, number>();
    for (const entry of windowEntries) {
      sessionDates.set(entry.date, (sessionDates.get(entry.date) ?? 0) + entry.factor);
    }
    const weeklyFrequency = sessionDates.size / activeWeeks;

    const lastEntry = allEntries.reduce<StimulusEntry | undefined>(
      (latest, entry) => (!latest || entry.ts > latest.ts ? entry : latest),
      undefined,
    );
    const lastTs = lastEntry?.ts ?? null;
    const daysSince = lastEntry ? Math.max(0, Math.round((todayTs - lastEntry.ts) / DAY_MS)) : null;
    const lastLabel = whenLabel(daysSince);
    const lastSessionSets = lastEntry
      ? allEntries
          .filter((entry) => entry.date === lastEntry.date)
          .reduce((sum, entry) => sum + entry.factor, 0)
      : 0;
    const hoursSince = lastTs === null ? Number.POSITIVE_INFINITY : (now - lastTs) / 3_600_000;
    const recoveryLeft = Math.max(0, Math.ceil(RECOVERY_HOURS - hoursSince));

    const groupExercises = exercises.filter(
      (exercise) => exerciseGroup.get(exercise.id) === definition.id,
    );
    const exerciseInsights: ExerciseInsight[] = [];
    const progressRates: number[] = [];

    for (const exercise of groupExercises) {
      const exerciseSets = setsByExercise.get(exercise.id) ?? [];
      if (!exerciseSets.length) continue;

      const sessionsMap = new Map<string, DatedSet[]>();
      for (const item of exerciseSets) {
        const bucket = sessionsMap.get(item.workout.id) ?? [];
        bucket.push(item);
        sessionsMap.set(item.workout.id, bucket);
      }
      const sessionTops: SessionTop[] = [...sessionsMap.values()]
        .map((sessionSets) => {
          const first = sessionSets[0];
          const top = [...sessionSets].sort(
            (a, b) => b.set.weight - a.set.weight || b.set.reps - a.set.reps,
          )[0];
          return {
            date: first.date,
            ts: first.ts,
            weight: top.set.weight,
            reps: top.set.reps,
            e1rm: estimateOneRepMax(top.set.weight, top.set.reps),
          };
        })
        .sort((a, b) => a.ts - b.ts);

      const last = sessionTops[sessionTops.length - 1];
      const previous = sessionTops[sessionTops.length - 2];
      if (!last) continue;

      const exerciseDaysSince = Math.max(0, Math.round((todayTs - last.ts) / DAY_MS));
      const signal = buildExerciseSignal(exercise, definition.id, last, previous, exerciseDaysSince);
      const trend: Trend =
        !previous
          ? 'flat'
          : last.e1rm > previous.e1rm * 1.02
            ? 'up'
            : last.e1rm < previous.e1rm * 0.97
              ? 'down'
              : 'flat';
      if (exerciseDaysSince <= ANALYSIS_WINDOW_DAYS && sessionTops.length >= 2) {
        progressRates.push(trendRate(trend));
      }

      const recentSets = exerciseSets.filter(
        (item) => item.date >= windowStart && item.date <= today,
      ).length;
      const bestE1rm = Math.max(...sessionTops.slice(-6).map((session) => session.e1rm));
      const relativeToBodyweight =
        profile.bodyWeightKg && last.weight > 0 ? bestE1rm / profile.bodyWeightKg : undefined;

      exerciseInsights.push({
        exerciseId: exercise.id,
        name: exerciseDisplayName(exercise),
        lastWeight: last.weight,
        lastReps: last.reps,
        lastTs: last.ts,
        lastDateLabel: whenLabel(exerciseDaysSince),
        lastSetLabel: setLabel(last.weight, last.reps),
        signal: signal.signal,
        signalLabel: signal.signalLabel,
        suggestion: signal.suggestion,
        nextWeight: signal.nextWeight,
        increment: signal.increment,
        relativeToBodyweight,
        trend,
        recentSets,
      });
    }

    exerciseInsights.sort(
      (a, b) => b.recentSets - a.recentSets || b.lastTs - a.lastTs,
    );
    const hasRecentExercises = exerciseInsights.some((exercise) => exercise.recentSets > 0);
    const visibleExercises = (
      hasRecentExercises
        ? exerciseInsights.filter((exercise) => exercise.recentSets > 0)
        : exerciseInsights
    ).slice(0, 3);

    const progressRate = progressRates.length
      ? progressRates.reduce((sum, rate) => sum + rate, 0) / progressRates.length
      : 0.5;
    const groupTrend: Trend = progressRate >= 0.7 ? 'up' : progressRate <= 0.35 ? 'down' : 'flat';
    const growthTarget = growthTargets.get(definition.id) ?? 10;
    const maintenanceTarget = maintenanceTargets.get(definition.id) ?? 5;
    const targetSets = targetSetsByGroup.get(definition.id) ?? maintenanceTarget;
    const targetKind: 'growth' | 'maintenance' =
      hasFocus && focusSet.has(definition.id) ? 'growth' : 'maintenance';

    let status: MuscleStatus = 'ontrack';
    if (!lastEntry) status = 'none';
    else if (hoursSince < RECOVERY_HOURS && lastSessionSets >= 3) status = 'recover';
    else if (daysSince !== null && daysSince >= 7) status = 'due';
    else if (
      weeklySets > growthTarget * 1.5 ||
      (weeklySets > growthTarget * 1.25 && weeklyFrequency >= 4)
    ) {
      status = 'overload';
    } else if (weeklySets < targetSets * 0.6) status = 'lagging';

    const volumeScore = 55 * Math.min(1, weeklySets / growthTarget);
    const frequencyScore = 20 * Math.min(1, weeklyFrequency / frequencyTarget);
    const progressScore = 25 * progressRate;
    const score = lastEntry
      ? clamp(Math.round(volumeScore + frequencyScore + progressScore), 0, 100)
      : 0;
    const level = lastEntry ? levelForScore(score) : 'none';
    const statusMeta = MUSCLE_STATUS_META[status];
    const readyExercise = exerciseInsights.find((exercise) => exercise.signal === 'increase');
    const actions = buildGroupActions({
      status,
      isFocus: focusSet.has(definition.id),
      targetKind,
      weeklySets,
      targetSets,
      growthTarget,
      lastLabel,
      lastSessionSets,
      recoveryLeft,
      readyExercise,
    });

    const gapToGrowth = Math.max(0, growthTarget - weeklySets);
    const statusPriority =
      status === 'none' ? 120 : status === 'lagging' ? 100 : status === 'due' ? 90 : status === 'ontrack' ? 20 : 0;
    const priority =
      statusPriority +
      gapToGrowth * 1.5 * definition.sizeWeight +
      (focusSet.has(definition.id) ? 70 : 0) +
      Math.min(20, (daysSince ?? 0) * 0.5);
    if (readyExercise) {
      increaseOpportunities.push({
        groupId: definition.id,
        priority,
        status,
        exercise: readyExercise,
      });
    }

    groupInsights.push({
      id: definition.id,
      label: definition.label,
      hint: definition.hint,
      score,
      level,
      levelLabel: MUSCLE_LEVEL_LABELS[level],
      status,
      statusLabel: statusMeta.label,
      statusTone: statusMeta.tone,
      weeklySets,
      targetSets,
      growthTarget,
      maintenanceTarget,
      targetKind,
      weeklyFrequency,
      lastTs,
      daysSince,
      lastLabel,
      lastSessionSets,
      trend: groupTrend,
      isFocus: focusSet.has(definition.id),
      actions: actions.slice(0, 3),
      exercises: visibleExercises,
      priority,
      hasData: Boolean(lastEntry),
    });
  }

  const hasData = [...entriesByGroup.values()].some((entries) => entries.length > 0);
  const focusInsights = groupInsights.filter((group) => group.isFocus);
  const suggestedFocus = [...groupInsights]
    .sort((a, b) => {
      const aGap = (a.growthTarget - Math.min(a.growthTarget, a.weeklySets)) *
        (MUSCLE_GROUPS.find((group) => group.id === a.id)?.sizeWeight ?? 1);
      const bGap = (b.growthTarget - Math.min(b.growthTarget, b.weeklySets)) *
        (MUSCLE_GROUPS.find((group) => group.id === b.id)?.sizeWeight ?? 1);
      return bGap - aGap || a.score - b.score;
    })
    .slice(0, 2);

  let nextSession: NextSession;
  if (!hasData) {
    nextSession = {
      kind: 'start',
      title: 'Начнём с базы',
      description:
        'Добавь первую тренировку с подходами — и помощник покажет, какие мышцы получают достаточно нагрузки, а где пора добавить объём.',
      groups: hasFocus ? focusInsights : suggestedFocus,
    };
  } else if (!hasFocus) {
    const canTrain = groupInsights.some(
      (group) => group.status !== 'recover' && group.status !== 'overload',
    );
    nextSession = canTrain
      ? {
          kind: 'choose-focus',
          title: `Кандидаты в фокус: ${formatGroupList(suggestedFocus)}`,
          description:
            'Сейчас подходы распределены на поддержку всех групп. Выбери 1–3 фокусные группы ниже — помощник перераспределит недельный объём на их рост.',
          groups: suggestedFocus,
        }
      : {
          kind: 'rest',
          title: 'Сначала восстановление',
          description:
            'Все мышцы недавно получили нагрузку. Дай им 48 часов, а затем выбери 1–3 фокусные группы — помощник соберёт новый план.',
          groups: [],
        };
  } else {
    const trainableFocus = focusInsights
      .filter((group) => group.status !== 'recover' && group.status !== 'overload')
      .sort((a, b) => b.priority - a.priority);
    const chosen = trainableFocus.slice(0, 3);

    if (!chosen.length) {
      nextSession = {
        kind: 'rest',
        title: 'Фокус пока отдыхает',
        description:
          'Все фокусные группы недавно получили нагрузку. Если тренируешься сегодня, возьми другую группу или сделай лёгкую сессию.',
        groups: focusInsights,
      };
    } else {
      const primary = chosen[0];
      const groupPhrase = chosen.length === 1 ? 'этой группы' : 'этих групп';
      let description: string;
      if (primary.status === 'none') {
        description = `С ${groupPhrase} можно начать: ${primary.targetSets} подх. в неделю хватит для первых результатов.`;
      } else if (primary.status === 'lagging') {
        const gap = Math.max(2, Math.ceil(primary.targetSets - primary.weeklySets));
        description =
          chosen.length === 1
            ? `Не хватает объёма: ${formatGroupList(chosen)}. Начни с этой группы и добери ${gap} подх./нед.`
            : `Не хватает объёма: ${formatGroupList(chosen)}. Начни с этих групп и добери объём до целей недели.`;
      } else if (primary.status === 'due') {
        description = `Пора вернуть: ${formatGroupList(chosen)}. Начни с 3–4 подходов без героизма.`;
      } else {
        description =
          'Фокусные группы получают достаточно объёма. Следующий шаг — добавлять вес, когда верх диапазона повторений закрыт.';
      }
      nextSession = {
        kind: 'train',
        title: `Фокус: ${formatGroupList(chosen)}`,
        description,
        groups: chosen,
      };
    }
  }

  const actions: PlanAction[] = [];
  if (!hasFocus && hasData) {
    actions.push({
      kind: 'focus',
      title: `Выбрать фокус: ${formatGroupList(suggestedFocus)}`,
      detail:
        'Сейчас объём распределён на поддержку всех мышц. Фокус даст этим группам цель на рост и более конкретные советы.',
    });
  }

  increaseOpportunities.sort((a, b) => {
    const aReady = a.status !== 'recover' && a.status !== 'overload' ? 1 : 0;
    const bReady = b.status !== 'recover' && b.status !== 'overload' ? 1 : 0;
    return (
      bReady - aReady ||
      b.priority - a.priority ||
      b.exercise.recentSets - a.exercise.recentSets
    );
  });
  const topIncrease = increaseOpportunities[0];
  if (topIncrease) {
    const { exercise, status, groupId } = topIncrease;
    actions.push({
      kind: 'increase',
      title: exercise.nextWeight
        ? `Поднять вес: ${exercise.name}`
        : `Усложнить: ${exercise.name}`,
      detail: `${exercise.suggestion}${
        status === 'recover' ? ' Сначала дай группе восстановиться.' : ''
      }`,
      muscleId: groupId,
      exerciseId: exercise.exerciseId,
    });
  }

  if (hasFocus) {
    const volumeCandidate = focusInsights
      .filter((group) => ['lagging', 'due', 'none'].includes(group.status))
      .sort((a, b) => b.priority - a.priority)[0];
    if (volumeCandidate) {
      const gap = Math.max(0, Math.ceil(volumeCandidate.targetSets - volumeCandidate.weeklySets));
      actions.push({
        kind: 'volume',
        title: `Добавить объём: ${volumeCandidate.label}`,
        detail:
          volumeCandidate.status === 'due'
            ? `Последняя нагрузка — ${volumeCandidate.lastLabel}. Верни группу в ближайшую тренировку с 3–4 подходов.`
            : `Сейчас ${formatNumber(volumeCandidate.weeklySets)} подх./нед при цели ${volumeCandidate.targetSets}. Нужно ещё ~${gap} подх. — лучше добавить их в 1–2 тренировки.`,
        muscleId: volumeCandidate.id,
      });
    }
  }

  const restCandidate = groupInsights
    .filter((group) => group.status === 'recover' || group.status === 'overload')
    .sort((a, b) => {
      if (a.status !== b.status) return a.status === 'recover' ? -1 : 1;
      if (a.status === 'recover') {
        return (
          b.lastSessionSets - a.lastSessionSets ||
          (b.lastTs ?? 0) - (a.lastTs ?? 0) ||
          b.priority - a.priority
        );
      }
      return b.weeklySets - a.weeklySets || b.priority - a.priority;
    })[0];
  if (restCandidate) {
    const hoursLeft = Math.max(
      0,
      Math.ceil(RECOVERY_HOURS - (restCandidate.lastTs === null ? 0 : (now - restCandidate.lastTs) / 3_600_000)),
    );
    actions.push({
      kind: 'rest',
      title: `Отдохнуть: ${restCandidate.label}`,
      detail:
        restCandidate.status === 'recover'
          ? `Нагрузка была ${restCandidate.lastLabel} (${formatNumber(
              restCandidate.lastSessionSets,
            )} подх.). До полного восстановления — ещё ~${hoursLeft} ч.`
          : `За 7 дней ${formatNumber(restCandidate.weeklySets)} подх. — выше рабочего диапазона. На следующей неделе убери 2–3 подхода.`,
      muscleId: restCandidate.id,
    });
  }

  if (!actions.length) {
    const fallback =
      [...focusInsights].sort((a, b) => b.priority - a.priority)[0] ??
      [...groupInsights].sort((a, b) => b.priority - a.priority)[0];
    if (fallback) {
      actions.push({
        kind: 'hold',
        title: `${fallback.label}: держим курс`,
        detail: `Объём ${formatNumber(fallback.weeklySets)} из ${fallback.targetSets} подх., прогресс ${
          TREND_LABELS[fallback.trend].toLocaleLowerCase('ru-RU')
        }. Продолжай в том же духе и повышай вес, когда закроешь повторения.`,
        muscleId: fallback.id,
      });
    }
  }

  return {
    groups: groupInsights,
    focusGroups: focusInsights,
    suggestedFocus,
    nextSession,
    actions: actions.slice(0, 4),
    hasData,
    hasFocus,
    weeklyBudget,
  };
}
