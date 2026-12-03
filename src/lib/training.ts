import { exerciseDisplayName } from './labels';
import {
  MUSCLE_GROUPS,
  muscleGroupHint,
  muscleGroupLabel,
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
  toDateKey,
  todayKey,
  workoutTimestamp,
} from './utils';
import { getLocale, t } from './i18n';

const DAY_MS = 86_400_000;
const ANALYSIS_WINDOW_DAYS = 28;
const SECONDARY_SET_FACTOR = 0.35;
const BASE_RECOVERY_HOURS = 48;
const LONG_RECOVERY_HOURS = 72;
const SHORT_RECOVERY_HOURS = 36;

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

export function experienceLabel(value: UserProfile['experience']) {
  return t(`profile.experience.${value}` as const);
}

export function modeLabel(value: UserProfile['mode']) {
  return t(`profile.mode.${value}` as const);
}

export type MuscleStatus = 'none' | 'recover' | 'overload' | 'lagging' | 'due' | 'ontrack';

export type MuscleLevel = 'none' | 'start' | 'base' | 'working' | 'good' | 'strong';

export type Trend = 'up' | 'flat' | 'down';

export type ExerciseSignal = 'increase' | 'reps' | 'hold' | 'deload';

export function muscleLevelLabel(value: MuscleLevel) {
  return t(`exerciseLevel.${value}` as const);
}

const STATUS_TONES: Record<MuscleStatus, 'brand' | 'warn' | 'danger' | 'quiet'> = {
  none: 'quiet',
  recover: 'quiet',
  overload: 'danger',
  lagging: 'warn',
  due: 'warn',
  ontrack: 'brand',
};

export function muscleStatusMeta(status: MuscleStatus) {
  return {
    label: t(`muscleStatus.${status}` as const),
    tone: STATUS_TONES[status],
  };
}

export function trendLabel(trend: Trend) {
  return t(`trend.${trend}` as const);
}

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
  weeklyFrequency: number;
  /** Exercises that give this group secondary load. */
  secondarySources: string[];
  lastTs: number | null;
  daysSince: number | null;
  lastLabel: string;
  lastSessionSets: number;
  lastSessionAvgReps: number;
  recoveryHours: number;
  trend: Trend;
  isFocus: boolean;
  actions: string[];
  exercises: ExerciseInsight[];
  /** Higher means the group should be trained sooner. */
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
  if (days === null) return t('coach.when.never');
  if (days <= 0) return t('coach.when.today');
  if (days === 1) return t('coach.when.yesterday');
  return t('coach.when.daysAgo', { count: days });
}

function formatGroupList(groups: MuscleInsight[]) {
  const labels = groups.map((group) => group.label.toLocaleLowerCase(getLocale()));
  if (!labels.length) return '';
  if (labels.length === 1) return labels[0];
  return new Intl.ListFormat(getLocale() === 'ru' ? 'ru-RU' : 'en-US', {
    style: 'long',
    type: 'conjunction',
  }).format(labels);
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

/**
 * e1RM of bodyweight and weighted sets cannot be compared: a bodyweight
 * set at 0 kg is not zero load. So the 0 <-> weight transition is handled
 * separately instead of by the e1RM formula.
 */
function exerciseTrend(previous: SessionTop | undefined, last: SessionTop): Trend {
  if (!previous) return 'flat';
  if (previous.weight <= 0 && last.weight <= 0) {
    if (last.reps > previous.reps) return 'up';
    if (last.reps < previous.reps) return 'down';
    return 'flat';
  }
  if (previous.weight <= 0) return 'up';
  if (last.weight <= 0) return 'down';
  if (last.e1rm > previous.e1rm * 1.02) return 'up';
  if (last.e1rm < previous.e1rm * 0.97) return 'down';
  return 'flat';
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
  return weight > 0
    ? t('workout.setWeightReps', { weight: formatWeight(weight), reps })
    : t('workout.setBodyweightReps', { reps });
}

function buildExerciseSignal(
  exercise: Exercise,
  groupId: MuscleGroupId,
  last: SessionTop,
  previous: SessionTop | undefined,
  daysSince: number,
) {
  const kg = (value: number) => t('units.kgValue', { value: formatWeight(value) });

  if (daysSince > 21) {
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: t('coach.signal.return'),
      suggestion:
        exercise.equipment === 'assisted'
          ? t('coach.suggestion.returnNoLoad')
          : last.weight > 0
            ? t('coach.suggestion.returnWeight', {
                weight: kg(roundToHalf(last.weight * 0.875)),
              })
            : t('coach.suggestion.returnComfort'),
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
        signalLabel: t('coach.signal.moreReps'),
        suggestion: t('coach.suggestion.assistedReps', { threshold }),
        nextWeight: undefined,
        increment: undefined,
      };
    }
    if (previous && last.reps >= previous.reps) {
      return {
        signal: 'increase' as ExerciseSignal,
        signalLabel: t('coach.signal.progress'),
        suggestion: t('coach.suggestion.assistedEasy'),
        nextWeight: undefined,
        increment: undefined,
      };
    }
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: t('coach.signal.hold'),
      suggestion: previous
        ? t('coach.suggestion.assistedHold', { reps: last.reps })
        : t('coach.suggestion.assistedFirst', { reps: last.reps }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  const previousBodyweight = previous ? previous.weight <= 0 : false;
  const lastBodyweight = last.weight <= 0;
  if (previous && previousBodyweight !== lastBodyweight) {
    if (lastBodyweight) {
      return {
        signal: 'hold' as ExerciseSignal,
        signalLabel: t('coach.signal.hold'),
        suggestion: enoughReps
          ? t('coach.suggestion.backBodyweightEnough', { reps: last.reps })
          : t('coach.suggestion.backBodyweightReps', { threshold }),
        nextWeight: undefined,
        increment: undefined,
      };
    }
    if (enoughReps) {
      return {
        signal: 'hold' as ExerciseSignal,
        signalLabel: t('coach.signal.cementWeight'),
        suggestion: t('coach.suggestion.cementAddedWeight', {
          weight: kg(last.weight),
          reps: last.reps,
        }),
        nextWeight: undefined,
        increment: undefined,
      };
    }
    return {
      signal: 'reps' as ExerciseSignal,
      signalLabel: t('coach.signal.moreReps'),
      suggestion: t('coach.suggestion.repsWithWeight', {
        weight: kg(last.weight),
        reps: last.reps,
        threshold,
      }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (last.weight <= 0) {
    if (enoughReps && previous && last.reps >= previous.reps) {
      return {
        signal: 'increase' as ExerciseSignal,
        signalLabel: t('coach.signal.progress'),
        suggestion: t('coach.suggestion.bodyweightProgress', { reps: last.reps }),
        nextWeight: undefined,
        increment: undefined,
      };
    }
    if (!enoughReps) {
      return {
        signal: 'reps' as ExerciseSignal,
        signalLabel: t('coach.signal.moreReps'),
        suggestion: t('coach.suggestion.bodyweightReps', { threshold }),
        nextWeight: undefined,
        increment: undefined,
      };
    }
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: t('coach.signal.hold'),
      suggestion: t('coach.suggestion.bodyweightHold', { reps: last.reps }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (enoughReps && previous && sameWeight && !e1rmDown) {
    const increment = weightIncrement(exercise, groupId);
    const nextWeight = roundToHalf(last.weight + increment);
    return {
      signal: 'increase' as ExerciseSignal,
      signalLabel: `${t('coach.signal.progress')} +${kg(increment)}`,
      suggestion: t('coach.suggestion.increase', {
        weight: kg(last.weight),
        reps: last.reps,
        nextWeight: kg(nextWeight),
      }),
      nextWeight,
      increment,
    };
  }

  if (enoughReps && !previous) {
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: t('coach.signal.hold'),
      suggestion: t('coach.suggestion.firstWeight', { reps: last.reps }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (enoughReps && e1rmUp && !sameWeight) {
    return {
      signal: 'hold' as ExerciseSignal,
      signalLabel: t('coach.signal.cementWeight'),
      suggestion: t('coach.suggestion.newWeightHold', { reps: last.reps }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (!enoughReps) {
    return {
      signal: 'reps' as ExerciseSignal,
      signalLabel: t('coach.signal.moreReps'),
      suggestion: t('coach.suggestion.moreReps', {
        reps: last.reps,
        threshold,
      }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  if (e1rmDown) {
    const weightDropped = previous ? last.weight < previous.weight - 0.01 : false;
    return {
      signal: (weightDropped ? 'deload' : 'hold') as ExerciseSignal,
      signalLabel: weightDropped
        ? t('coach.signal.reduceWeight')
        : t('coach.signal.keepWeight'),
      suggestion: weightDropped
        ? t('coach.suggestion.deload')
        : t('coach.suggestion.repsDropped', {
            reps: last.reps,
            previous: previous
              ? t('coach.suggestion.afterReps', { reps: previous.reps })
              : '',
          }),
      nextWeight: undefined,
      increment: undefined,
    };
  }

  return {
    signal: 'hold' as ExerciseSignal,
    signalLabel: t('coach.signal.keepWeight'),
    suggestion: t('coach.suggestion.holdWeight', { reps: last.reps }),
    nextWeight: undefined,
    increment: undefined,
  };
}

function buildGroupActions(args: {
  status: MuscleStatus;
  isFocus: boolean;
  mode: UserProfile['mode'];
  weeklySets: number;
  weeklyFrequency: number;
  targetSets: number;
  lastLabel: string;
  lastSessionSets: number;
  lastSessionAvgReps: number;
  recoveryLeft: number;
  readyExercise?: ExerciseInsight;
}) {
  const {
    status,
    isFocus,
    mode,
    weeklySets,
    weeklyFrequency,
    targetSets,
    lastLabel,
    lastSessionSets,
    lastSessionAvgReps,
    recoveryLeft,
    readyExercise,
  } = args;
  const actions: string[] = [];
  const gap = Math.max(0, Math.ceil(targetSets - weeklySets));
  const avgRepsLabel =
    lastSessionAvgReps > 0
      ? t('coach.action.avgReps', { reps: formatNumber(lastSessionAvgReps, 0) })
      : '';

  if (status === 'none') {
    actions.push(t('coach.action.noData'));
    if (isFocus) {
      actions.push(t('coach.action.noDataFocus', { target: targetSets }));
    }
    return actions;
  }

  if (status === 'recover') {
    actions.push(
      t('coach.action.recoverLoad', {
        last: lastLabel,
        sets: t('units.setsShort', { value: formatNumber(lastSessionSets) }),
        avg: avgRepsLabel,
        hours: recoveryLeft,
      }),
    );
    if (readyExercise) {
      actions.push(
        readyExercise.nextWeight
          ? t('coach.action.recoverIncrease', { name: readyExercise.name })
          : t('coach.action.recoverProgress', { name: readyExercise.name }),
      );
    }
    return actions;
  }

  if (status === 'overload') {
    actions.push(
      t('coach.action.overloadWeekly', {
        sets: t('units.setsShort', { value: formatNumber(weeklySets) }),
        frequency: formatNumber(weeklyFrequency),
      }),
    );
    actions.push(t('coach.action.overloadReduce'));
    if (recoveryLeft > 0) {
      actions.push(t('coach.action.overloadRecovery', { hours: recoveryLeft }));
    }
    if (readyExercise) {
      actions.push(t('coach.action.overloadIncrease', { name: readyExercise.name }));
    }
    return actions;
  }

  if (status === 'due') {
    actions.push(t('coach.action.dueRecover', { last: lastLabel }));
    actions.push(
      isFocus
        ? t('coach.action.dueFocus', { target: targetSets })
        : t('coach.action.dueMaintain'),
    );
    return actions;
  }

  if (status === 'lagging') {
    actions.push(
      weeklyFrequency >= 2
        ? t('coach.action.laggingFrequent', {
            sets: formatNumber(weeklySets),
            target: targetSets,
            gap,
          })
        : t('coach.action.laggingRare', {
            sets: formatNumber(weeklySets),
            target: targetSets,
            gap,
          }),
    );
    if (readyExercise) {
      actions.push(t('coach.action.laggingStart', { name: readyExercise.name }));
    }
    return actions;
  }

  if (readyExercise) {
    actions.push(
      t('coach.action.increase', {
        name: readyExercise.name,
        suggestion: readyExercise.suggestion,
      }),
    );
  } else if (mode === 'growth' && isFocus) {
    actions.push(
      weeklyFrequency <= 1.2 && weeklySets >= targetSets * 0.8
        ? t('coach.action.targetReachedFrequent')
        : t('coach.action.targetReachedFocus'),
    );
  } else {
    actions.push(t('coach.action.targetReached'));
  }
  if (isFocus && weeklySets < targetSets) {
    actions.push(
      t('coach.action.remaining', {
        sets: formatNumber(targetSets - weeklySets),
      }),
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
    const adjusted = group.growthBase * EXPERIENCE_MULTIPLIER[profile.experience];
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
    const maintenance = maintenanceTargets.get(item.id) ?? 5;
    const allocated = Math.round((weeklyBudget * item.weight) / totalTargetWeight);
    let target: number;
    if (profile.mode === 'maintain') {
      target = maintenance;
    } else if (hasFocus && focusSet.has(item.id)) {
      target = clamp(allocated, maintenance, growth);
    } else {
      const baseGrowth = Math.max(maintenance, Math.round(growth * 0.7));
      target = clamp(allocated, maintenance, baseGrowth);
    }
    targetSetsByGroup.set(item.id, target);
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
    const lastSessionEntries = lastEntry
      ? allEntries.filter((entry) => entry.date === lastEntry.date)
      : [];
    const lastSessionSets = lastSessionEntries.length;
    const lastSessionAvgReps = lastSessionSets
      ? lastSessionEntries.reduce((sum, entry) => sum + entry.reps, 0) / lastSessionSets
      : 0;
    const heavySession =
      lastSessionSets >= 8 ||
      (lastSessionSets >= 4 && lastSessionAvgReps > 0 && lastSessionAvgReps <= 6);
    const lightSession =
      lastSessionSets > 0 && lastSessionSets <= 3 && lastSessionAvgReps >= 12;
    const recoveryHours = heavySession
      ? LONG_RECOVERY_HOURS
      : lightSession
        ? SHORT_RECOVERY_HOURS
        : BASE_RECOVERY_HOURS;
    const hoursSince = lastTs === null ? Number.POSITIVE_INFINITY : (now - lastTs) / 3_600_000;
    const recoveryLeft = Math.max(0, Math.ceil(recoveryHours - hoursSince));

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
      const trend = exerciseTrend(previous, last);
      if (exerciseDaysSince <= ANALYSIS_WINDOW_DAYS && sessionTops.length >= 2) {
        progressRates.push(trendRate(trend));
      }

      const recentSets = exerciseSets.filter(
        (item) => item.date >= windowStart && item.date <= today,
      ).length;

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

    const volumeOverload =
      weeklySets > growthTarget * 1.5 ||
      (weeklySets > growthTarget * 1.25 && weeklyFrequency >= 4);

    let status: MuscleStatus = 'ontrack';
    if (!lastEntry) status = 'none';
    else if (volumeOverload) status = 'overload';
    else if (hoursSince < recoveryHours && lastSessionSets >= 3) status = 'recover';
    else if (daysSince !== null && daysSince >= 7) status = 'due';
    else if (weeklySets < targetSets * 0.6) status = 'lagging';
    const levelTarget = Math.max(targetSets, growthTarget * 0.8);
    const volumeScore = 55 * Math.min(1, weeklySets / levelTarget);
    const frequencyScore = 20 * Math.min(1, weeklyFrequency / frequencyTarget);
    const progressScore = 25 * progressRate;
    const score = lastEntry
      ? clamp(Math.round(volumeScore + frequencyScore + progressScore), 0, 100)
      : 0;
    const level = lastEntry ? levelForScore(score) : 'none';
    const statusMeta = muscleStatusMeta(status);
    const readyExercise = exerciseInsights.find((exercise) => exercise.signal === 'increase');
    const actions = buildGroupActions({
      status,
      isFocus: focusSet.has(definition.id),
      mode: profile.mode,
      weeklySets,
      weeklyFrequency,
      targetSets,
      lastLabel,
      lastSessionSets,
      lastSessionAvgReps,
      recoveryLeft,
      readyExercise,
    });

    const secondarySources = [
      ...new Set(
        windowEntries
          .filter((entry) => exerciseGroup.get(entry.exerciseId) !== definition.id)
          .map((entry) => {
            const exercise = exerciseById.get(entry.exerciseId);
            return exercise ? exerciseDisplayName(exercise) : '';
          })
          .filter(Boolean),
      ),
    ].slice(0, 4);

    const gapToTarget = Math.max(0, targetSets - weeklySets);
    const canTrain = status !== 'recover' && status !== 'overload';
    const statusPriority =
      status === 'none' ? 90 : status === 'lagging' ? 60 : status === 'due' ? 50 : status === 'ontrack' ? 10 : 0;
    const stagnationPriority = groupTrend === 'down' ? 25 : groupTrend === 'flat' ? 10 : 0;
    const priority =
      (canTrain ? 400 : 0) +
      statusPriority +
      (focusSet.has(definition.id) ? 150 : 0) +
      gapToTarget * 8 +
      stagnationPriority +
      Math.min(20, (daysSince ?? 0) * 1.5);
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
      label: muscleGroupLabel(definition.id),
      hint: muscleGroupHint(definition.id),
      score,
      level,
      levelLabel: muscleLevelLabel(level),
      status,
      statusLabel: statusMeta.label,
      statusTone: statusMeta.tone,
      weeklySets,
      targetSets,
      weeklyFrequency,
      secondarySources,
      lastTs,
      daysSince,
      lastLabel,
      lastSessionSets,
      lastSessionAvgReps,
      recoveryHours,
      trend: groupTrend,
      isFocus: focusSet.has(definition.id),
      actions: actions.slice(0, 3),
      exercises: visibleExercises,
      priority,
      hasData: Boolean(lastEntry),
    });
  }

  groupInsights.sort(
    (a, b) =>
      b.priority - a.priority ||
      Number(b.isFocus) - Number(a.isFocus) ||
      a.score - b.score ||
      MUSCLE_GROUPS.findIndex((group) => group.id === a.id) -
        MUSCLE_GROUPS.findIndex((group) => group.id === b.id),
  );

  const hasData = [...entriesByGroup.values()].some((entries) => entries.length > 0);
  const focusInsights = groupInsights.filter((group) => group.isFocus);
  const suggestedFocus = [...groupInsights]
    .sort((a, b) => {
      const aGrowth = growthTargets.get(a.id) ?? 10;
      const bGrowth = growthTargets.get(b.id) ?? 10;
      const aGap = (aGrowth - Math.min(aGrowth, a.weeklySets)) *
        (MUSCLE_GROUPS.find((group) => group.id === a.id)?.sizeWeight ?? 1);
      const bGap = (bGrowth - Math.min(bGrowth, b.weeklySets)) *
        (MUSCLE_GROUPS.find((group) => group.id === b.id)?.sizeWeight ?? 1);
      return bGap - aGap || a.score - b.score;
    })
    .slice(0, 2);

  let nextSession: NextSession;
  if (!hasData) {
    nextSession = {
      kind: 'start',
      title: t('coach.next.start.title'),
      description: t('coach.next.start.description'),
      groups: hasFocus
        ? focusInsights
        : profile.mode === 'growth'
          ? suggestedFocus
          : [],
    };
  } else if (!hasFocus) {
    const trainable = groupInsights
      .filter((group) => group.status !== 'recover' && group.status !== 'overload')
      .sort((a, b) => b.priority - a.priority);
    if (!trainable.length) {
      nextSession = {
        kind: 'rest',
        title: t('coach.next.rest.title'),
        description: t('coach.next.rest.description'),
        groups: [],
      };
    } else if (profile.mode === 'maintain') {
      nextSession = {
        kind: 'train',
        title: t('coach.next.maintain.title'),
        description: t('coach.next.maintain.description'),
        groups: trainable.slice(0, 3),
      };
    } else {
      nextSession = {
        kind: 'choose-focus',
        title: t('coach.next.chooseFocus.title', {
          groups: formatGroupList(suggestedFocus),
        }),
        description: t('coach.next.chooseFocus.description'),
        groups: suggestedFocus,
      };
    }
  } else {
    const trainableFocus = focusInsights
      .filter((group) => group.status !== 'recover' && group.status !== 'overload')
      .sort((a, b) => b.priority - a.priority);
    const chosen = trainableFocus.slice(0, 3);

    if (!chosen.length) {
      nextSession = {
        kind: 'rest',
        title: t('coach.next.focusRest.title'),
        description: t('coach.next.focusRest.description'),
        groups: focusInsights,
      };
    } else {
      const primary = chosen[0];
      let description: string;
      if (primary.status === 'none') {
        description = t('coach.next.begin', {
          groups: formatGroupList(chosen),
          target: primary.targetSets,
        });
      } else if (primary.status === 'lagging') {
        const gap = Math.max(2, Math.ceil(primary.targetSets - primary.weeklySets));
        description = t(
          chosen.length === 1 ? 'coach.next.laggingSingle' : 'coach.next.laggingMany',
          { groups: formatGroupList(chosen), gap },
        );
      } else if (primary.status === 'due') {
        description = t('coach.next.due', { groups: formatGroupList(chosen) });
      } else {
        description =
          profile.mode === 'maintain'
            ? t('coach.next.maintainOnTrack')
            : t('coach.next.focusOnTrack');
      }
      nextSession = {
        kind: 'train',
        title: t(
          profile.mode === 'maintain' ? 'coach.next.maintainTitle' : 'coach.next.focusTitle',
          { groups: formatGroupList(chosen) },
        ),
        description,
        groups: chosen,
      };
    }
  }

  const actions: PlanAction[] = [];
  if (profile.mode === 'growth' && !hasFocus && hasData) {
    actions.push({
      kind: 'focus',
      title: t('coach.plan.chooseFocus.title', {
        groups: formatGroupList(suggestedFocus),
      }),
      detail: t('coach.plan.chooseFocus.detail'),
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
        ? t('coach.plan.increaseWeight.title', { name: exercise.name })
        : t('coach.plan.progress.title', { name: exercise.name }),
      detail: `${exercise.suggestion}${
        status === 'recover' ? t('coach.plan.recoverFirst') : ''
      }`,
      muscleId: groupId,
      exerciseId: exercise.exerciseId,
    });
  }

  const volumePool = hasFocus ? focusInsights : groupInsights;
  const volumeCandidate = volumePool
    .filter((group) => ['lagging', 'due', 'none'].includes(group.status))
    .sort((a, b) => b.priority - a.priority)[0];
  if (volumeCandidate) {
    const gap = Math.max(0, Math.ceil(volumeCandidate.targetSets - volumeCandidate.weeklySets));
    actions.push({
      kind: 'volume',
      title: t('coach.plan.addVolume.title', { label: volumeCandidate.label }),
      detail:
        volumeCandidate.status === 'due'
          ? t('coach.plan.volumeDue', { last: volumeCandidate.lastLabel })
          : t('coach.plan.volumeLacking', {
              sets: formatNumber(volumeCandidate.weeklySets),
              target: volumeCandidate.targetSets,
              gap,
              advice:
                volumeCandidate.weeklyFrequency >= 2
                  ? t('coach.plan.volumeLackingAdd')
                  : t('coach.plan.volumeLackingFew'),
            }),
      muscleId: volumeCandidate.id,
    });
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
      Math.ceil(
        restCandidate.recoveryHours -
          (restCandidate.lastTs === null ? 0 : (now - restCandidate.lastTs) / 3_600_000),
      ),
    );
    actions.push({
      kind: 'rest',
      title: t('coach.plan.rest.title', { label: restCandidate.label }),
      detail:
        restCandidate.status === 'recover'
          ? t('coach.plan.restRecover', {
              last: restCandidate.lastLabel,
              sets: t('units.setsShort', {
                value: formatNumber(restCandidate.lastSessionSets),
              }),
              hours: hoursLeft,
            })
          : t('coach.plan.restOverload', {
              sets: t('units.setsShort', {
                value: formatNumber(restCandidate.weeklySets),
              }),
            }),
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
        title: t('coach.plan.hold.title', { label: fallback.label }),
        detail: t('coach.plan.hold.detail', {
          sets: formatNumber(fallback.weeklySets),
          target: fallback.targetSets,
          trend: trendLabel(fallback.trend).toLocaleLowerCase(getLocale()),
        }),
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
  };
}
