import type { Exercise } from './types';
import { capitalize, capitalizeWords } from './utils';
import { getLocale, translateCatalog } from './i18n';

const MEDIA_BASE = 'https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/';

export function mediaUrl(path?: string) {
  if (!path) return undefined;
  // Catalog rows coming from the server already carry an absolute CDN URL;
  // older locally stored dataset rows keep the relative path.
  if (/^(?:https?:)?\/\//i.test(path) || path.startsWith('data:')) return path;
  return MEDIA_BASE + path;
}

export const CATEGORY_ORDER = [
  'chest',
  'back',
  'upper legs',
  'shoulders',
  'upper arms',
  'waist',
  'lower legs',
  'lower arms',
  'neck',
  'cardio',
] as const;

export const EQUIPMENT_ORDER = [
  'barbell',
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
  'tire',
] as const;

export const TARGET_ORDER = [
  'abdominals',
  'abductors',
  'abs',
  'adductors',
  'ankle stabilizers',
  'ankles',
  'back',
  'biceps',
  'brachialis',
  'calves',
  'cardiovascular system',
  'chest',
  'core',
  'deltoids',
  'delts',
  'feet',
  'forearms',
  'glutes',
  'grip muscles',
  'groin',
  'hamstrings',
  'hands',
  'hip flexors',
  'inner thighs',
  'latissimus dorsi',
  'lats',
  'levator scapulae',
  'lower abs',
  'lower back',
  'obliques',
  'pectorals',
  'quadriceps',
  'quads',
  'rear deltoids',
  'rhomboids',
  'rotator cuff',
  'serratus anterior',
  'shins',
  'shoulders',
  'soleus',
  'spine',
  'sternocleidomastoid',
  'trapezius',
  'traps',
  'triceps',
  'upper back',
  'upper chest',
  'wrist extensors',
  'wrist flexors',
  'wrists',
] as const;

export function categoryLabel(value: string) {
  return translateCatalog('category', value, capitalizeWords(value));
}

export function equipmentLabel(value: string) {
  return translateCatalog('equipment', value, capitalizeWords(value));
}

export function targetLabel(value: string) {
  return translateCatalog('target', value, capitalizeWords(value));
}

export function exerciseDisplayName(exercise: Pick<Exercise, 'name' | 'nameRu' | 'aliasRu'>) {
  if (getLocale() === 'ru') {
    if (exercise.nameRu) return capitalize(exercise.nameRu);
    if (exercise.aliasRu) return capitalize(exercise.aliasRu);
    if (/[а-яё]/i.test(exercise.name)) return capitalize(exercise.name);
  }
  return capitalizeWords(exercise.name);
}

/** The name in the other language, shown as a subtitle when it differs. */
export function exerciseSecondaryName(
  exercise: Pick<Exercise, 'name' | 'nameRu' | 'aliasRu'>,
) {
  const primary = exerciseDisplayName(exercise);
  const candidates =
    getLocale() === 'ru'
      ? [exercise.name]
      : [exercise.aliasRu, exercise.nameRu];
  const value = candidates.find(Boolean);
  if (!value) return undefined;
  const formatted = capitalizeWords(value);
  if (formatted.toLowerCase() === primary.toLowerCase()) return undefined;
  return formatted;
}

export function exerciseSteps(exercise: Pick<Exercise, 'instructionStepsEn' | 'instructionStepsRu'>) {
  const en = exercise.instructionStepsEn ?? [];
  const ru = exercise.instructionStepsRu ?? [];
  if (getLocale() === 'ru') return ru.length ? ru : en;
  return en.length ? en : ru;
}

export function exerciseMeta(exercise: Pick<Exercise, 'equipment' | 'target'>) {
  return `${equipmentLabel(exercise.equipment)} · ${targetLabel(exercise.target)}`;
}
