import type { Exercise, MuscleGroupId } from './types';
import type { MessageKey } from './i18n/messages';
import { t } from './i18n';

export const MAX_FOCUS_GROUPS = 3;

export interface MuscleGroupDefinition {
  id: MuscleGroupId;
  label: string;
  hint: string;
  /** How large the group is — affects the weekly volume split. */
  sizeWeight: number;
  /** Weekly set target for growth in an average athlete. */
  growthBase: number;
  /** Dataset target muscles. */
  targetAliases: string[];
  /** Fallback when an exercise has an unknown target. */
  category?: string;
}

export const MUSCLE_GROUPS: MuscleGroupDefinition[] = [
  {
    id: 'chest',
    label: 'Chest',
    hint: 'Presses and flyes',
    sizeWeight: 1.4,
    growthBase: 14,
    category: 'chest',
    targetAliases: ['pectorals', 'chest', 'upper chest', 'грудь', 'грудные', 'грудные мышцы'],
  },
  {
    id: 'back',
    label: 'Back',
    hint: 'Rows and pull-ups',
    sizeWeight: 1.4,
    growthBase: 15,
    category: 'back',
    targetAliases: [
      'lats',
      'latissimus dorsi',
      'back',
      'upper back',
      'lower back',
      'spine',
      'traps',
      'trapezius',
      'rhomboids',
      'levator scapulae',
      'широчайшие',
      'спина',
      'верх спины',
      'поясница',
      'трапеции',
      'ромбовидные',
    ],
  },
  {
    id: 'shoulders',
    label: 'Shoulders',
    hint: 'Presses and raises',
    sizeWeight: 1,
    growthBase: 12,
    category: 'shoulders',
    targetAliases: [
      'delts',
      'deltoids',
      'shoulders',
      'rear deltoids',
      'rotator cuff',
      'плечи',
      'дельты',
      'дельтовидные',
      'задние дельты',
      'вращательная манжета',
    ],
  },
  {
    id: 'biceps',
    label: 'Biceps',
    hint: 'Curls',
    sizeWeight: 1,
    growthBase: 10,
    targetAliases: ['biceps', 'brachialis', 'бицепс', 'бицепсы', 'плечевая мышца'],
  },
  {
    id: 'triceps',
    label: 'Triceps',
    hint: 'Triceps extensions',
    sizeWeight: 1,
    growthBase: 12,
    targetAliases: ['triceps', 'трицепс', 'трицепсы'],
  },
  {
    id: 'forearms',
    label: 'Forearms',
    hint: 'Grip and wrists',
    sizeWeight: 0.6,
    growthBase: 6,
    category: 'lower arms',
    targetAliases: [
      'forearms',
      'grip muscles',
      'wrist flexors',
      'wrist extensors',
      'wrists',
      'hands',
      'предплечья',
      'предплечье',
      'хват',
      'мышцы хвата',
      'сгибатели запястья',
      'разгибатели запястья',
      'запястья',
      'кисти',
    ],
  },
  {
    id: 'core',
    label: 'Core',
    hint: 'Crunches and planks',
    sizeWeight: 0.6,
    growthBase: 9,
    category: 'waist',
    targetAliases: [
      'abs',
      'abdominals',
      'core',
      'lower abs',
      'obliques',
      'serratus anterior',
      'hip flexors',
      'пресс',
      'кор',
      'нижний пресс',
      'косые',
      'косые мышцы',
      'передняя зубчатая',
      'сгибатели бедра',
    ],
  },
  {
    id: 'quads',
    label: 'Quads',
    hint: 'Squats and lunges',
    sizeWeight: 1.4,
    growthBase: 14,
    category: 'upper legs',
    targetAliases: [
      'quads',
      'quadriceps',
      'квадрицепс',
      'квадрицепсы',
      'четырёхглавая',
      'четырехглавая',
      'передняя поверхность бедра',
    ],
  },
  {
    id: 'hamstrings',
    label: 'Hamstrings',
    hint: 'Curls and Romanian deadlifts',
    sizeWeight: 1,
    growthBase: 11,
    category: 'upper legs',
    targetAliases: [
      'hamstrings',
      'бицепс бедра',
      'бицепсы бедра',
      'задняя поверхность бедра',
    ],
  },
  {
    id: 'glutes',
    label: 'Glutes',
    hint: 'Bridges, pulls, and lunges',
    sizeWeight: 1.4,
    growthBase: 12,
    category: 'upper legs',
    targetAliases: [
      'glutes',
      'abductors',
      'adductors',
      'inner thighs',
      'groin',
      'ягодицы',
      'ягодичная',
      'отводящие',
      'приводящие',
      'внутренняя поверхность бедра',
      'пахи',
    ],
  },
  {
    id: 'calves',
    label: 'Calves',
    hint: 'Calf raises',
    sizeWeight: 0.6,
    growthBase: 9,
    category: 'lower legs',
    targetAliases: [
      'calves',
      'soleus',
      'shins',
      'ankles',
      'ankle stabilizers',
      'икры',
      'голени',
      'камбаловидная',
      'голеностоп',
      'стабилизаторы голеностопа',
    ],
  },
];

export function muscleGroupLabel(id: MuscleGroupId) {
  return t(`muscle.${id}.label` as MessageKey);
}

export function muscleGroupHint(id: MuscleGroupId) {
  return t(`muscle.${id}.hint` as MessageKey);
}

const CATEGORY_FALLBACK: Record<string, MuscleGroupId | undefined> = {
  chest: 'chest',
  back: 'back',
  shoulders: 'shoulders',
  'lower arms': 'forearms',
  waist: 'core',
  'lower legs': 'calves',
  'upper legs': 'quads',
  'upper arms': undefined,
  neck: undefined,
  cardio: undefined,
};

function normalize(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ');
}

const TARGET_TO_GROUP = new Map<string, MuscleGroupId>();
for (const group of MUSCLE_GROUPS) {
  for (const alias of group.targetAliases) {
    TARGET_TO_GROUP.set(normalize(alias), group.id);
  }
}

export function isMuscleGroupId(value: string): value is MuscleGroupId {
  return MUSCLE_GROUPS.some((group) => group.id === value);
}

function groupFromTarget(value: string) {
  return TARGET_TO_GROUP.get(normalize(value));
}

function groupFromName(
  exercise: Pick<Exercise, 'name' | 'nameRu' | 'aliasRu' | 'target'>,
  candidates?: MuscleGroupId[],
) {
  const text = normalize(
    [exercise.target, exercise.name, exercise.nameRu ?? '', exercise.aliasRu ?? ''].join(' '),
  );
  const groups = candidates
    ? MUSCLE_GROUPS.filter((group) => candidates.includes(group.id))
    : MUSCLE_GROUPS;
  let best: { id: MuscleGroupId; length: number } | undefined;
  for (const group of groups) {
    for (const alias of group.targetAliases) {
      const normalized = normalize(alias);
      if (normalized.length < 4 || !text.includes(normalized)) continue;
      if (!best || normalized.length > best.length) best = { id: group.id, length: normalized.length };
    }
  }
  return best?.id;
}

/**
 * In the dataset many squats, lunges, and leg presses target the glutes,
 * while the main load is on the quads. Resolve by name; otherwise squats
 * and leg presses would not count toward the quads.
 */
const LEG_NAME_RULES: Array<{ pattern: RegExp; group: MuscleGroupId }> = [
  { pattern: /(calf|calves|икр|голен|носк)/, group: 'calves' },
  { pattern: /(leg curl|hamstring curl|inverse leg curl|сгибани[ея] ног)/, group: 'hamstrings' },
  {
    pattern: /(romanian|stiff[ -]?leg|straight[ -]?leg|good morning|румынск|прям[ыо]х ног)/,
    group: 'hamstrings',
  },
  { pattern: /(leg extension|разгибани[ея] ног)/, group: 'quads' },
  { pattern: /(leg press|жим ног)/, group: 'quads' },
  { pattern: /(\brow\b)/, group: 'back' },
  { pattern: /(squat|присед)/, group: 'quads' },
  { pattern: /(lunge|step[ -]?up|выпад)/, group: 'quads' },
  { pattern: /(deadlift|становая)/, group: 'glutes' },
  {
    pattern: /(hip thrust|glute bridge|hip extension|kickback|abduction|adduction|ягодич|мост|отведени|приведени)/,
    group: 'glutes',
  },
];

function groupFromLegName(
  exercise: Pick<Exercise, 'name' | 'nameRu' | 'aliasRu'>,
): MuscleGroupId | undefined {
  const text = normalize(
    [exercise.name, exercise.nameRu ?? '', exercise.aliasRu ?? ''].join(' '),
  );
  for (const rule of LEG_NAME_RULES) {
    if (rule.pattern.test(text)) return rule.group;
  }
  return undefined;
}

/** Primary exercise group: for legs by name, then target and category. */
export function resolveExerciseMuscleGroup(
  exercise: Pick<Exercise, 'target' | 'category' | 'name' | 'nameRu' | 'aliasRu'>,
): MuscleGroupId | undefined {
  const category = normalize(exercise.category);
  if (category === 'upper legs') {
    const byLegName = groupFromLegName(exercise);
    if (byLegName) return byLegName;
  }

  const byTarget = groupFromTarget(exercise.target);
  if (byTarget) return byTarget;

  if (category === 'upper legs') {
    const byName = groupFromName(exercise, ['quads', 'hamstrings', 'glutes']);
    if (byName) return byName;
  } else if (category === 'upper arms') {
    const byName = groupFromName(exercise, ['biceps', 'triceps']);
    if (byName) return byName;
  }

  return CATEGORY_FALLBACK[category] ?? groupFromName(exercise);
}

/** Secondary groups that receive partial volume. */
export function secondaryMuscleGroups(
  exercise: Pick<Exercise, 'secondaryMuscles' | 'target'>,
  primary: MuscleGroupId,
): MuscleGroupId[] {
  const groups = new Set<MuscleGroupId>();
  for (const muscle of exercise.secondaryMuscles) {
    const group = groupFromTarget(muscle);
    if (group && group !== primary) groups.add(group);
  }
  // If the primary group was resolved by name, the original target still
  // receives partial load: for example, glutes from squats and leg presses.
  const targetGroup = groupFromTarget(exercise.target);
  if (targetGroup && targetGroup !== primary) groups.add(targetGroup);
  return [...groups];
}
