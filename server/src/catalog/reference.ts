/**
 * Server-side copy of the app's exercise vocabulary.
 *
 * The source of truth for the SPA is `src/lib/muscles.ts` and
 * `src/lib/labels.ts`. The Worker package is deployed independently, so the
 * values are duplicated here and covered by a unit test that compares the
 * canonical ids with the SPA catalog. Keep labels/order in sync with the SPA.
 */

export type MuscleGroupId =
  | "chest"
  | "back"
  | "shoulders"
  | "biceps"
  | "triceps"
  | "forearms"
  | "core"
  | "quads"
  | "hamstrings"
  | "glutes"
  | "calves";

export interface MuscleGroupDefinition {
  id: MuscleGroupId;
  label: string;
  hint: string;
  sizeWeight: number;
  growthBase: number;
  targetAliases: string[];
  category?: string;
}

export const MUSCLE_GROUPS: MuscleGroupDefinition[] = [
  {
    id: "chest",
    label: "Грудь",
    hint: "Жимы и сведения",
    sizeWeight: 1.4,
    growthBase: 14,
    category: "chest",
    targetAliases: ["pectorals", "chest", "upper chest", "грудь", "грудные", "грудные мышцы"],
  },
  {
    id: "back",
    label: "Спина",
    hint: "Тяги и подтягивания",
    sizeWeight: 1.4,
    growthBase: 15,
    category: "back",
    targetAliases: [
      "lats",
      "latissimus dorsi",
      "back",
      "upper back",
      "lower back",
      "spine",
      "traps",
      "trapezius",
      "rhomboids",
      "levator scapulae",
      "широчайшие",
      "спина",
      "верх спины",
      "поясница",
      "трапеции",
      "ромбовидные",
    ],
  },
  {
    id: "shoulders",
    label: "Плечи",
    hint: "Жимы и махи",
    sizeWeight: 1,
    growthBase: 12,
    category: "shoulders",
    targetAliases: [
      "delts",
      "deltoids",
      "shoulders",
      "rear deltoids",
      "rotator cuff",
      "плечи",
      "дельты",
      "дельтовидные",
      "задние дельты",
      "вращательная манжета",
    ],
  },
  {
    id: "biceps",
    label: "Бицепс",
    hint: "Сгибания рук",
    sizeWeight: 1,
    growthBase: 10,
    targetAliases: ["biceps", "brachialis", "бицепс", "бицепсы", "плечевая мышца"],
  },
  {
    id: "triceps",
    label: "Трицепс",
    hint: "Разгибания рук",
    sizeWeight: 1,
    growthBase: 12,
    targetAliases: ["triceps", "трицепс", "трицепсы"],
  },
  {
    id: "forearms",
    label: "Предплечья",
    hint: "Хват и запястья",
    sizeWeight: 0.6,
    growthBase: 6,
    category: "lower arms",
    targetAliases: [
      "forearms",
      "grip muscles",
      "wrist flexors",
      "wrist extensors",
      "wrists",
      "hands",
      "предплечья",
      "предплечье",
      "хват",
      "мышцы хвата",
      "сгибатели запястья",
      "разгибатели запястья",
      "запястья",
      "кисти",
    ],
  },
  {
    id: "core",
    label: "Пресс и кор",
    hint: "Скручивания и планки",
    sizeWeight: 0.6,
    growthBase: 9,
    category: "waist",
    targetAliases: [
      "abs",
      "abdominals",
      "core",
      "lower abs",
      "obliques",
      "serratus anterior",
      "hip flexors",
      "пресс",
      "кор",
      "нижний пресс",
      "косые",
      "косые мышцы",
      "передняя зубчатая",
      "сгибатели бедра",
    ],
  },
  {
    id: "quads",
    label: "Квадрицепсы",
    hint: "Приседы и выпады",
    sizeWeight: 1.4,
    growthBase: 14,
    category: "upper legs",
    targetAliases: [
      "quads",
      "quadriceps",
      "квадрицепс",
      "квадрицепсы",
      "четырёхглавая",
      "четырехглавая",
      "передняя поверхность бедра",
    ],
  },
  {
    id: "hamstrings",
    label: "Бицепс бедра",
    hint: "Сгибания и румынская тяга",
    sizeWeight: 1,
    growthBase: 11,
    category: "upper legs",
    targetAliases: ["hamstrings", "бицепс бедра", "бицепсы бедра", "задняя поверхность бедра"],
  },
  {
    id: "glutes",
    label: "Ягодицы",
    hint: "Мосты, тяги и выпады",
    sizeWeight: 1.4,
    growthBase: 12,
    category: "upper legs",
    targetAliases: [
      "glutes",
      "abductors",
      "adductors",
      "inner thighs",
      "groin",
      "ягодицы",
      "ягодичная",
      "отводящие",
      "приводящие",
      "внутренняя поверхность бедра",
      "пахи",
    ],
  },
  {
    id: "calves",
    label: "Икры",
    hint: "Подъёмы на носки",
    sizeWeight: 0.6,
    growthBase: 9,
    category: "lower legs",
    targetAliases: [
      "calves",
      "soleus",
      "shins",
      "ankles",
      "ankle stabilizers",
      "икры",
      "голени",
      "камбаловидная",
      "голеностоп",
      "стабилизаторы голеностопа",
    ],
  },
];

export const CATEGORY_ORDER = [
  "chest",
  "back",
  "upper legs",
  "shoulders",
  "upper arms",
  "waist",
  "lower legs",
  "lower arms",
  "neck",
  "cardio",
] as const;

export const CATEGORY_LABELS: Record<string, string> = {
  chest: "Грудь",
  back: "Спина",
  "upper legs": "Ноги",
  shoulders: "Плечи",
  "upper arms": "Руки",
  waist: "Пресс и кор",
  "lower legs": "Голени",
  "lower arms": "Предплечья",
  neck: "Шея",
  cardio: "Кардио",
};

export const EQUIPMENT_ORDER = [
  "barbell",
  "dumbbell",
  "body weight",
  "cable",
  "leverage machine",
  "smith machine",
  "ez barbell",
  "kettlebell",
  "band",
  "resistance band",
  "weighted",
  "stability ball",
  "medicine ball",
  "sled machine",
  "trap bar",
  "olympic barbell",
  "assisted",
  "bosu ball",
  "stationary bike",
  "elliptical machine",
  "skierg machine",
  "stepmill machine",
  "upper body ergometer",
  "rope",
  "roller",
  "wheel roller",
  "hammer",
  "tire",
] as const;

export const EQUIPMENT_LABELS: Record<string, string> = {
  barbell: "Штанга",
  dumbbell: "Гантели",
  "body weight": "Свой вес",
  cable: "Блок",
  "leverage machine": "Тренажёр",
  "smith machine": "Смит",
  "ez barbell": "EZ-штанга",
  kettlebell: "Гиря",
  band: "Резинка",
  "resistance band": "Эспандер",
  weighted: "С отягощением",
  "stability ball": "Фитбол",
  "medicine ball": "Медбол",
  "sled machine": "Платформа",
  "trap bar": "Трап-гриф",
  "olympic barbell": "Олимпийская штанга",
  assisted: "С поддержкой",
  "bosu ball": "Босу",
  "stationary bike": "Велотренажёр",
  "elliptical machine": "Эллипс",
  "skierg machine": "SkiErg",
  "stepmill machine": "Степпер",
  "upper body ergometer": "Ручной эргометр",
  rope: "Канат",
  roller: "Ролик",
  "wheel roller": "Колесо для пресса",
  hammer: "Кувалда",
  tire: "Покрышка",
};

export type EquipmentKind = "free_weight" | "machine" | "bodyweight" | "cardio" | "other";

export const EQUIPMENT_KINDS: Record<string, EquipmentKind> = {
  barbell: "free_weight",
  dumbbell: "free_weight",
  "body weight": "bodyweight",
  cable: "machine",
  "leverage machine": "machine",
  "smith machine": "machine",
  "ez barbell": "free_weight",
  kettlebell: "free_weight",
  band: "other",
  "resistance band": "other",
  weighted: "bodyweight",
  "stability ball": "other",
  "medicine ball": "free_weight",
  "sled machine": "machine",
  "trap bar": "free_weight",
  "olympic barbell": "free_weight",
  assisted: "bodyweight",
  "bosu ball": "other",
  "stationary bike": "cardio",
  "elliptical machine": "cardio",
  "skierg machine": "cardio",
  "stepmill machine": "cardio",
  "upper body ergometer": "cardio",
  rope: "other",
  roller: "other",
  "wheel roller": "other",
  hammer: "free_weight",
  tire: "free_weight",
};

export const TARGET_LABELS: Record<string, string> = {
  abdominals: "Пресс",
  abductors: "Отводящие мышцы",
  abs: "Пресс",
  adductors: "Приводящие мышцы",
  "ankle stabilizers": "Стабилизаторы голеностопа",
  ankles: "Голеностопы",
  back: "Спина",
  biceps: "Бицепс",
  brachialis: "Плечевая мышца",
  calves: "Икры",
  "cardiovascular system": "Сердечно-сосудистая",
  chest: "Грудь",
  core: "Кор",
  deltoids: "Дельты",
  delts: "Дельты",
  feet: "Стопы",
  forearms: "Предплечья",
  glutes: "Ягодицы",
  "grip muscles": "Мышцы хвата",
  groin: "Пахи",
  hamstrings: "Бицепс бедра",
  hands: "Кисти",
  "hip flexors": "Сгибатели бедра",
  "inner thighs": "Внутренняя поверхность бёдер",
  "latissimus dorsi": "Широчайшие",
  lats: "Широчайшие",
  "levator scapulae": "Мышца, поднимающая лопатку",
  "lower abs": "Нижний пресс",
  "lower back": "Поясница",
  obliques: "Косые мышцы",
  pectorals: "Грудные",
  quadriceps: "Квадрицепсы",
  quads: "Квадрицепсы",
  "rear deltoids": "Задние дельты",
  rhomboids: "Ромбовидные",
  "rotator cuff": "Вращательная манжета",
  "serratus anterior": "Передняя зубчатая",
  shins: "Голени",
  shoulders: "Плечи",
  soleus: "Камбаловидная",
  spine: "Разгибатели спины",
  sternocleidomastoid: "Грудино-ключично-сосцевидная",
  trapezius: "Трапеции",
  traps: "Трапеции",
  triceps: "Трицепс",
  "upper back": "Верх спины",
  "upper chest": "Верх груди",
  "wrist extensors": "Разгибатели запястья",
  "wrist flexors": "Сгибатели запястья",
  wrists: "Запястья",
};

export const EQUIPMENT_KIND_LABELS: Record<EquipmentKind, string> = {
  free_weight: "Свободный вес",
  machine: "Тренажёр",
  bodyweight: "Свой вес",
  cardio: "Кардио",
  other: "Прочее",
};

export interface DatasetExercise {
  id: string;
  name: string;
  name_ru?: string;
  category: string;
  equipment: string;
  target: string;
  muscle_group: string;
  secondary_muscles: string[];
  steps_ru: string[];
  image: string;
  gif: string;
  attribution: string;
}

const ALIASES: Record<string, string> = {
  "barbell bench press": "Жим штанги лёжа",
  "barbell incline bench press": "Жим штанги на наклонной",
  "dumbbell bench press": "Жим гантелей лёжа",
  "barbell full squat": "Приседания со штангой",
  "barbell deadlift": "Становая тяга",
  "barbell romanian deadlift": "Румынская тяга",
  "dumbbell romanian deadlift": "Румынская тяга с гантелями",
  "barbell bent over row": "Тяга штанги в наклоне",
  "barbell pendlay row": "Тяга Пендли",
  "barbell seated overhead press": "Жим штанги сидя",
  "barbell curl": "Подъём штанги на бицепс",
  "ez barbell curl": "Подъём EZ-штанги на бицепс",
  "dumbbell biceps curl": "Сгибания на бицепс с гантелями",
  "dumbbell lateral raise": "Разведения гантелей в стороны",
  "dumbbell arnold press": "Жим Арнольда",
  "pull-up": "Подтягивания",
  "chin-up": "Подтягивания обратным хватом",
  "barbell shrug": "Шраги со штангой",
  "barbell lunge": "Выпады со штангой",
  "lever leg extension": "Разгибания ног в тренажёре",
  "cable triceps pushdown (v-bar)": "Разгибания на трицепс на блоке",
  "cable seated high row (v-bar)": "Тяга сидя на блоке",
  "cable lat pulldown full range of motion": "Тяга верхнего блока",
  "cable seated crunch": "Скручивания на блоке",
  "barbell upright row": "Тяга к подбородку",
  "cable seated chest press": "Жим от груди на блоке",
  "barbell seated behind head military press": "Жим штанги из-за головы",
};

export function getAlias(name: string) {
  return ALIASES[name.toLowerCase()];
}

export function normalizeText(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/ё/g, "е")
    .replace(/[_\-\u2010-\u2015]+/g, " ")
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function buildSearchText(name: string, nameRu?: string, alias?: string) {
  return normalizeText([name, nameRu, alias].filter(Boolean).join(" "));
}

const CATEGORY_FALLBACK: Record<string, MuscleGroupId | undefined> = {
  chest: "chest",
  back: "back",
  shoulders: "shoulders",
  "lower arms": "forearms",
  waist: "core",
  "lower legs": "calves",
  "upper legs": "quads",
  "upper arms": undefined,
  neck: undefined,
  cardio: undefined,
};

const TARGET_TO_GROUP = new Map<string, MuscleGroupId>();
for (const group of MUSCLE_GROUPS) {
  for (const alias of group.targetAliases) {
    TARGET_TO_GROUP.set(normalizeText(alias), group.id);
  }
}

export function isMuscleGroupId(value: string): value is MuscleGroupId {
  return MUSCLE_GROUPS.some((group) => group.id === value);
}

function groupFromTarget(value: string) {
  return TARGET_TO_GROUP.get(normalizeText(value));
}

function groupFromName(
  exercise: Pick<DatasetExercise, "name" | "name_ru" | "target"> & { aliasRu?: string },
  candidates?: MuscleGroupId[],
) {
  const text = normalizeText(
    [exercise.target, exercise.name, exercise.name_ru ?? "", exercise.aliasRu ?? ""].join(" "),
  );
  const groups = candidates
    ? MUSCLE_GROUPS.filter((group) => candidates.includes(group.id))
    : MUSCLE_GROUPS;
  let best: { id: MuscleGroupId; length: number } | undefined;
  for (const group of groups) {
    for (const alias of group.targetAliases) {
      const normalized = normalizeText(alias);
      if (normalized.length < 4 || !text.includes(normalized)) continue;
      if (!best || normalized.length > best.length) best = { id: group.id, length: normalized.length };
    }
  }
  return best?.id;
}

const LEG_NAME_RULES: Array<{ pattern: RegExp; group: MuscleGroupId }> = [
  { pattern: /(calf|calves|икр|голен|носк)/, group: "calves" },
  { pattern: /(leg curl|hamstring curl|inverse leg curl|сгибани[ея] ног)/, group: "hamstrings" },
  {
    pattern: /(romanian|stiff[ -]?leg|straight[ -]?leg|good morning|румынск|прям[ыо]х ног)/,
    group: "hamstrings",
  },
  { pattern: /(leg extension|разгибани[ея] ног)/, group: "quads" },
  { pattern: /(leg press|жим ног)/, group: "quads" },
  { pattern: /(\brow\b)/, group: "back" },
  { pattern: /(squat|присед)/, group: "quads" },
  { pattern: /(lunge|step[ -]?up|выпад)/, group: "quads" },
  { pattern: /(deadlift|становая)/, group: "glutes" },
  {
    pattern: /(hip thrust|glute bridge|hip extension|kickback|abduction|adduction|ягодич|мост|отведени|приведени)/,
    group: "glutes",
  },
];

function groupFromLegName(
  exercise: Pick<DatasetExercise, "name" | "name_ru"> & { aliasRu?: string },
): MuscleGroupId | undefined {
  const text = normalizeText(
    [exercise.name, exercise.name_ru ?? "", exercise.aliasRu ?? ""].join(" "),
  );
  for (const rule of LEG_NAME_RULES) {
    if (rule.pattern.test(text)) return rule.group;
  }
  return undefined;
}

/** Port of `resolveExerciseMuscleGroup` from src/lib/muscles.ts. */
export function resolveExerciseMuscleGroup(
  exercise: Pick<DatasetExercise, "target" | "category" | "name" | "name_ru" | "secondary_muscles"> & {
    aliasRu?: string;
  },
): MuscleGroupId {
  const category = normalizeText(exercise.category);
  if (category === "upper legs") {
    const byLegName = groupFromLegName(exercise);
    if (byLegName) return byLegName;
  }

  const byTarget = groupFromTarget(exercise.target);
  if (byTarget) return byTarget;

  if (category === "upper legs") {
    const byName = groupFromName(exercise, ["quads", "hamstrings", "glutes"]);
    if (byName) return byName;
  } else if (category === "upper arms") {
    const byName = groupFromName(exercise, ["biceps", "triceps"]);
    if (byName) return byName;
  }

  // The dataset has 28 cardio rows (category `cardio`) for which the SPA
  // resolver returns undefined. The D1 column is NOT NULL and the app keeps
  // exactly 11 groups, so these rows fall back to `core` (whole-body work) and
  // remain searchable; this is the only deliberate deviation from the port.
  return CATEGORY_FALLBACK[category] ?? groupFromName(exercise) ?? "core";
}

/** Port of `secondaryMuscleGroups` from src/lib/muscles.ts. */
export function secondaryMuscleGroups(
  exercise: Pick<DatasetExercise, "secondary_muscles" | "target">,
  primary: MuscleGroupId,
): MuscleGroupId[] {
  const groups = new Set<MuscleGroupId>();
  for (const muscle of exercise.secondary_muscles ?? []) {
    const group = groupFromTarget(muscle);
    if (group && group !== primary) groups.add(group);
  }
  const targetGroup = groupFromTarget(exercise.target);
  if (targetGroup && targetGroup !== primary) groups.add(targetGroup);
  return [...groups];
}
