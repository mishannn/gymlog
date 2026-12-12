"""Exercise vocabulary, shared by the catalog seed and the MCP tools.

This is a direct port of the TypeScript reference module. Labels and ids stay
in sync with the SPA catalog.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TypedDict


@dataclass(frozen=True)
class MuscleGroupDefinition:
    id: str
    label: str
    hint: str
    size_weight: float
    growth_base: int
    target_aliases: tuple[str, ...]
    category: str | None = None


MUSCLE_GROUPS: list[MuscleGroupDefinition] = [
    *(
        MuscleGroupDefinition(
            id=item["id"],
            label=item["label"],
            hint=item["hint"],
            size_weight=item["sizeWeight"],
            growth_base=item["growthBase"],
            target_aliases=tuple(item["targetAliases"]),
            category=item.get("category"),
        )
        for item in [{'id': 'chest',
  'label': 'Грудь',
  'hint': 'Жимы и сведения',
  'sizeWeight': 1.4,
  'growthBase': 14,
  'category': 'chest',
  'targetAliases': ['pectorals', 'chest', 'upper chest', 'грудь', 'грудные', 'грудные мышцы']},
 {'id': 'back',
  'label': 'Спина',
  'hint': 'Тяги и подтягивания',
  'sizeWeight': 1.4,
  'growthBase': 15,
  'category': 'back',
  'targetAliases': ['lats',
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
                    'ромбовидные']},
 {'id': 'shoulders',
  'label': 'Плечи',
  'hint': 'Жимы и махи',
  'sizeWeight': 1,
  'growthBase': 12,
  'category': 'shoulders',
  'targetAliases': ['delts',
                    'deltoids',
                    'shoulders',
                    'rear deltoids',
                    'rotator cuff',
                    'плечи',
                    'дельты',
                    'дельтовидные',
                    'задние дельты',
                    'вращательная манжета']},
 {'id': 'biceps',
  'label': 'Бицепс',
  'hint': 'Сгибания рук',
  'sizeWeight': 1,
  'growthBase': 10,
  'targetAliases': ['biceps', 'brachialis', 'бицепс', 'бицепсы', 'плечевая мышца']},
 {'id': 'triceps',
  'label': 'Трицепс',
  'hint': 'Разгибания рук',
  'sizeWeight': 1,
  'growthBase': 12,
  'targetAliases': ['triceps', 'трицепс', 'трицепсы']},
 {'id': 'forearms',
  'label': 'Предплечья',
  'hint': 'Хват и запястья',
  'sizeWeight': 0.6,
  'growthBase': 6,
  'category': 'lower arms',
  'targetAliases': ['forearms',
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
                    'кисти']},
 {'id': 'core',
  'label': 'Пресс и кор',
  'hint': 'Скручивания и планки',
  'sizeWeight': 0.6,
  'growthBase': 9,
  'category': 'waist',
  'targetAliases': ['abs',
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
                    'сгибатели бедра']},
 {'id': 'quads',
  'label': 'Квадрицепсы',
  'hint': 'Приседы и выпады',
  'sizeWeight': 1.4,
  'growthBase': 14,
  'category': 'upper legs',
  'targetAliases': ['quads',
                    'quadriceps',
                    'квадрицепс',
                    'квадрицепсы',
                    'четырёхглавая',
                    'четырехглавая',
                    'передняя поверхность бедра']},
 {'id': 'hamstrings',
  'label': 'Бицепс бедра',
  'hint': 'Сгибания и румынская тяга',
  'sizeWeight': 1,
  'growthBase': 11,
  'category': 'upper legs',
  'targetAliases': ['hamstrings', 'бицепс бедра', 'бицепсы бедра', 'задняя поверхность бедра']},
 {'id': 'glutes',
  'label': 'Ягодицы',
  'hint': 'Мосты, тяги и выпады',
  'sizeWeight': 1.4,
  'growthBase': 12,
  'category': 'upper legs',
  'targetAliases': ['glutes',
                    'abductors',
                    'adductors',
                    'inner thighs',
                    'groin',
                    'ягодицы',
                    'ягодичная',
                    'отводящие',
                    'приводящие',
                    'внутренняя поверхность бедра',
                    'пахи']},
 {'id': 'calves',
  'label': 'Икры',
  'hint': 'Подъёмы на носки',
  'sizeWeight': 0.6,
  'growthBase': 9,
  'category': 'lower legs',
  'targetAliases': ['calves',
                    'soleus',
                    'shins',
                    'ankles',
                    'ankle stabilizers',
                    'икры',
                    'голени',
                    'камбаловидная',
                    'голеностоп',
                    'стабилизаторы голеностопа']}]
    )
]

CATEGORY_ORDER = ['chest',
 'back',
 'upper legs',
 'shoulders',
 'upper arms',
 'waist',
 'lower legs',
 'lower arms',
 'neck',
 'cardio']

CATEGORY_LABELS = {'chest': 'Грудь',
 'back': 'Спина',
 'upper legs': 'Ноги',
 'shoulders': 'Плечи',
 'upper arms': 'Руки',
 'waist': 'Пресс и кор',
 'lower legs': 'Голени',
 'lower arms': 'Предплечья',
 'neck': 'Шея',
 'cardio': 'Кардио'}

EQUIPMENT_ORDER = ['barbell',
 'dumbbell',
 'body weight',
 'cable',
 'leverage machine',
 'smith machine',
 'ez barbell',
 'kettlebell',
 'band',
 'resistance band',
 'weighted',
 'stability ball',
 'medicine ball',
 'sled machine',
 'trap bar',
 'olympic barbell',
 'assisted',
 'bosu ball',
 'stationary bike',
 'elliptical machine',
 'skierg machine',
 'stepmill machine',
 'upper body ergometer',
 'rope',
 'roller',
 'wheel roller',
 'hammer',
 'tire']

EQUIPMENT_LABELS = {'barbell': 'Штанга',
 'dumbbell': 'Гантели',
 'body weight': 'Свой вес',
 'cable': 'Блок',
 'leverage machine': 'Тренажёр',
 'smith machine': 'Смит',
 'ez barbell': 'EZ-штанга',
 'kettlebell': 'Гиря',
 'band': 'Резинка',
 'resistance band': 'Эспандер',
 'weighted': 'С отягощением',
 'stability ball': 'Фитбол',
 'medicine ball': 'Медбол',
 'sled machine': 'Платформа',
 'trap bar': 'Трап-гриф',
 'olympic barbell': 'Олимпийская штанга',
 'assisted': 'С поддержкой',
 'bosu ball': 'Босу',
 'stationary bike': 'Велотренажёр',
 'elliptical machine': 'Эллипс',
 'skierg machine': 'SkiErg',
 'stepmill machine': 'Степпер',
 'upper body ergometer': 'Ручной эргометр',
 'rope': 'Канат',
 'roller': 'Ролик',
 'wheel roller': 'Колесо для пресса',
 'hammer': 'Кувалда',
 'tire': 'Покрышка'}

EQUIPMENT_KINDS = {'barbell': 'free_weight',
 'dumbbell': 'free_weight',
 'body weight': 'bodyweight',
 'cable': 'machine',
 'leverage machine': 'machine',
 'smith machine': 'machine',
 'ez barbell': 'free_weight',
 'kettlebell': 'free_weight',
 'band': 'other',
 'resistance band': 'other',
 'weighted': 'bodyweight',
 'stability ball': 'other',
 'medicine ball': 'free_weight',
 'sled machine': 'machine',
 'trap bar': 'free_weight',
 'olympic barbell': 'free_weight',
 'assisted': 'bodyweight',
 'bosu ball': 'other',
 'stationary bike': 'cardio',
 'elliptical machine': 'cardio',
 'skierg machine': 'cardio',
 'stepmill machine': 'cardio',
 'upper body ergometer': 'cardio',
 'rope': 'other',
 'roller': 'other',
 'wheel roller': 'other',
 'hammer': 'free_weight',
 'tire': 'free_weight'}

TARGET_LABELS = {'abdominals': 'Пресс',
 'abductors': 'Отводящие мышцы',
 'abs': 'Пресс',
 'adductors': 'Приводящие мышцы',
 'ankle stabilizers': 'Стабилизаторы голеностопа',
 'ankles': 'Голеностопы',
 'back': 'Спина',
 'biceps': 'Бицепс',
 'brachialis': 'Плечевая мышца',
 'calves': 'Икры',
 'cardiovascular system': 'Сердечно-сосудистая',
 'chest': 'Грудь',
 'core': 'Кор',
 'deltoids': 'Дельты',
 'delts': 'Дельты',
 'feet': 'Стопы',
 'forearms': 'Предплечья',
 'glutes': 'Ягодицы',
 'grip muscles': 'Мышцы хвата',
 'groin': 'Пахи',
 'hamstrings': 'Бицепс бедра',
 'hands': 'Кисти',
 'hip flexors': 'Сгибатели бедра',
 'inner thighs': 'Внутренняя поверхность бёдер',
 'latissimus dorsi': 'Широчайшие',
 'lats': 'Широчайшие',
 'levator scapulae': 'Мышца, поднимающая лопатку',
 'lower abs': 'Нижний пресс',
 'lower back': 'Поясница',
 'obliques': 'Косые мышцы',
 'pectorals': 'Грудные',
 'quadriceps': 'Квадрицепсы',
 'quads': 'Квадрицепсы',
 'rear deltoids': 'Задние дельты',
 'rhomboids': 'Ромбовидные',
 'rotator cuff': 'Вращательная манжета',
 'serratus anterior': 'Передняя зубчатая',
 'shins': 'Голени',
 'shoulders': 'Плечи',
 'soleus': 'Камбаловидная',
 'spine': 'Разгибатели спины',
 'sternocleidomastoid': 'Грудино-ключично-сосцевидная',
 'trapezius': 'Трапеции',
 'traps': 'Трапеции',
 'triceps': 'Трицепс',
 'upper back': 'Верх спины',
 'upper chest': 'Верх груди',
 'wrist extensors': 'Разгибатели запястья',
 'wrist flexors': 'Сгибатели запястья',
 'wrists': 'Запястья'}


class DatasetExercise(TypedDict, total=False):
    id: str
    name: str
    name_ru: str
    category: str
    equipment: str
    target: str
    muscle_group: str
    secondary_muscles: list[str]
    steps_ru: list[str]
    steps_en: list[str]
    image: str
    gif: str
    attribution: str


ALIASES: dict[str, str] = {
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
}


def get_alias(name: str) -> str | None:
    return ALIASES.get(name.lower())


def normalize_text(value: str) -> str:
    value = value.strip().lower().replace("ё", "е")
    value = re.sub(r"[_\-\u2010-\u2015]+", " ", value)
    value = re.sub(r"[^\w\s]", " ", value)
    value = value.replace("_", " ")
    return re.sub(r"\s+", " ", value).strip()


def build_search_text(name: str, name_ru: str | None = None, alias: str | None = None) -> str:
    return normalize_text(" ".join(part for part in (name, name_ru, alias) if part))


CATEGORY_FALLBACK: dict[str, str | None] = {
    "chest": "chest",
    "back": "back",
    "shoulders": "shoulders",
    "lower arms": "forearms",
    "waist": "core",
    "lower legs": "calves",
    "upper legs": "quads",
    "upper arms": None,
    "neck": None,
    "cardio": None,
}

_TARGET_TO_GROUP: dict[str, str] = {}
for _group in MUSCLE_GROUPS:
    for _alias in _group.target_aliases:
        _TARGET_TO_GROUP[normalize_text(_alias)] = _group.id


def _group_from_target(value: str) -> str | None:
    return _TARGET_TO_GROUP.get(normalize_text(value))


def _group_from_name(exercise: dict, candidates: list[str] | None = None) -> str | None:
    text = normalize_text(
        " ".join(
            [
                exercise.get("target", ""),
                exercise.get("name", ""),
                exercise.get("name_ru") or "",
                exercise.get("aliasRu") or "",
            ]
        )
    )
    groups = [g for g in MUSCLE_GROUPS if not candidates or g.id in candidates]
    best: tuple[str, int] | None = None
    for group in groups:
        for alias in group.target_aliases:
            normalized = normalize_text(alias)
            if len(normalized) < 4 or normalized not in text:
                continue
            if best is None or len(normalized) > best[1]:
                best = (group.id, len(normalized))
    return best[0] if best else None


LEG_NAME_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(calf|calves|икр|голен|носк)"), "calves"),
    (re.compile(r"(leg curl|hamstring curl|inverse leg curl|сгибани[ея] ног)"), "hamstrings"),
    (re.compile(r"(romanian|stiff[ -]?leg|straight[ -]?leg|good morning|румынск|прям[ыо]х ног)"), "hamstrings"),
    (re.compile(r"(leg extension|разгибани[ея] ног)"), "quads"),
    (re.compile(r"(leg press|жим ног)"), "quads"),
    (re.compile(r"(\brow\b)"), "back"),
    (re.compile(r"(squat|присед)"), "quads"),
    (re.compile(r"(lunge|step[ -]?up|выпад)"), "quads"),
    (re.compile(r"(deadlift|становая)"), "glutes"),
    (re.compile(r"(hip thrust|glute bridge|hip extension|kickback|abduction|adduction|ягодич|мост|отведени|приведени)"), "glutes"),
]


def _group_from_leg_name(exercise: dict) -> str | None:
    text = normalize_text(" ".join([exercise.get("name", ""), exercise.get("name_ru") or "", exercise.get("aliasRu") or ""]))
    for pattern, group in LEG_NAME_RULES:
        if pattern.search(text):
            return group
    return None


def resolve_exercise_muscle_group(exercise: dict) -> str:
    category = normalize_text(exercise.get("category", ""))
    if category == "upper legs":
        by_leg_name = _group_from_leg_name(exercise)
        if by_leg_name:
            return by_leg_name

    by_target = _group_from_target(exercise.get("target", ""))
    if by_target:
        return by_target

    if category == "upper legs":
        by_name = _group_from_name(exercise, ["quads", "hamstrings", "glutes"])
        if by_name:
            return by_name
    elif category == "upper arms":
        by_name = _group_from_name(exercise, ["biceps", "triceps"])
        if by_name:
            return by_name

    fallback = CATEGORY_FALLBACK.get(category)
    if fallback:
        return fallback
    return _group_from_name(exercise) or "core"


def secondary_muscle_groups(exercise: dict, primary: str) -> list[str]:
    groups: set[str] = set()
    for muscle in exercise.get("secondary_muscles") or []:
        group = _group_from_target(muscle)
        if group and group != primary:
            groups.add(group)
    target_group = _group_from_target(exercise.get("target", ""))
    if target_group and target_group != primary:
        groups.add(target_group)
    return sorted(groups)
