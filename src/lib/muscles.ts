import type { Exercise, MuscleGroupId } from './types';

export const MAX_FOCUS_GROUPS = 3;

export interface MuscleGroupDefinition {
  id: MuscleGroupId;
  label: string;
  hint: string;
  /** Насколько крупная группа — влияет на распределение недельного объёма. */
  sizeWeight: number;
  /** Ориентир по подходам в неделю для роста у среднего атлета. */
  growthBase: number;
  /** Целевые мышцы из датасета. */
  targetAliases: string[];
  /** Запасной вариант, если у упражнения незнакомый target. */
  category?: string;
}

export const MUSCLE_GROUPS: MuscleGroupDefinition[] = [
  {
    id: 'chest',
    label: 'Грудь',
    hint: 'Жимы и сведения',
    sizeWeight: 1.4,
    growthBase: 14,
    category: 'chest',
    targetAliases: ['pectorals', 'chest', 'upper chest', 'грудь', 'грудные', 'грудные мышцы'],
  },
  {
    id: 'back',
    label: 'Спина',
    hint: 'Тяги и подтягивания',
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
    label: 'Плечи',
    hint: 'Жимы и махи',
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
    label: 'Бицепс',
    hint: 'Сгибания рук',
    sizeWeight: 1,
    growthBase: 10,
    targetAliases: ['biceps', 'brachialis', 'бицепс', 'бицепсы', 'плечевая мышца'],
  },
  {
    id: 'triceps',
    label: 'Трицепс',
    hint: 'Разгибания рук',
    sizeWeight: 1,
    growthBase: 12,
    targetAliases: ['triceps', 'трицепс', 'трицепсы'],
  },
  {
    id: 'forearms',
    label: 'Предплечья',
    hint: 'Хват и запястья',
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
    label: 'Пресс и кор',
    hint: 'Скручивания и планки',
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
    label: 'Квадрицепсы',
    hint: 'Приседы и выпады',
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
    label: 'Бицепс бедра',
    hint: 'Сгибания и румынская тяга',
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
    label: 'Ягодицы',
    hint: 'Мосты, тяги и выпады',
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
    label: 'Икры',
    hint: 'Подъёмы на носки',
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
 * В датасете у многих приседов, выпадов и жимов ногами target — ягодицы,
 * хотя основная нагрузка приходится на квадрицепс. Уточняем по названию,
 * иначе присед и жим ногами не засчитываются квадрицепсам.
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

/** Основная группа упражнения: для ног — по названию, затем target и категория. */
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

/** Вторичные группы для распределения частичного объёма. */
export function secondaryMuscleGroups(
  exercise: Pick<Exercise, 'secondaryMuscles' | 'target'>,
  primary: MuscleGroupId,
): MuscleGroupId[] {
  const groups = new Set<MuscleGroupId>();
  for (const muscle of exercise.secondaryMuscles) {
    const group = groupFromTarget(muscle);
    if (group && group !== primary) groups.add(group);
  }
  // Если основную группу уточнили по названию, исходный target всё равно
  // получает частичную нагрузку: например, ягодицы — от приседа и жима ногами.
  const targetGroup = groupFromTarget(exercise.target);
  if (targetGroup && targetGroup !== primary) groups.add(targetGroup);
  return [...groups];
}
