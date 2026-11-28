const ALIASES: Record<string, string> = {
  'barbell bench press': 'Жим штанги лёжа',
  'barbell incline bench press': 'Жим штанги на наклонной',
  'dumbbell bench press': 'Жим гантелей лёжа',
  'barbell full squat': 'Приседания со штангой',
  'barbell deadlift': 'Становая тяга',
  'barbell romanian deadlift': 'Румынская тяга',
  'dumbbell romanian deadlift': 'Румынская тяга с гантелями',
  'barbell bent over row': 'Тяга штанги в наклоне',
  'barbell pendlay row': 'Тяга Пендли',
  'barbell seated overhead press': 'Жим штанги сидя',
  'barbell curl': 'Подъём штанги на бицепс',
  'ez barbell curl': 'Подъём EZ-штанги на бицепс',
  'dumbbell biceps curl': 'Сгибания на бицепс с гантелями',
  'dumbbell lateral raise': 'Разведения гантелей в стороны',
  'dumbbell arnold press': 'Жим Арнольда',
  'pull-up': 'Подтягивания',
  'chin-up': 'Подтягивания обратным хватом',
  'barbell shrug': 'Шраги со штангой',
  'barbell lunge': 'Выпады со штангой',
  'lever leg extension': 'Разгибания ног в тренажёре',
  'cable triceps pushdown (v-bar)': 'Разгибания на трицепс на блоке',
  'cable seated high row (v-bar)': 'Тяга сидя на блоке',
  'cable lat pulldown full range of motion': 'Тяга верхнего блока',
  'cable seated crunch': 'Скручивания на блоке',
  'barbell upright row': 'Тяга к подбородку',
  'cable seated chest press': 'Жим от груди на блоке',
  'barbell seated behind head military press': 'Жим штанги из-за головы',
};

export function getAlias(name: string) {
  return ALIASES[name.toLowerCase()];
}

export function buildSearchText(name: string, nameRu?: string, alias?: string) {
  return [name, nameRu, alias]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/\s+/g, ' ')
    .trim();
}
