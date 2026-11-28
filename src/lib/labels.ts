import type { Exercise } from './types';
import { capitalize, capitalizeWords } from './utils';

const MEDIA_BASE = 'https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/';

export function mediaUrl(path?: string) {
  return path ? MEDIA_BASE + path : undefined;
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

export const CATEGORY_LABELS: Record<string, string> = {
  chest: 'Грудь',
  back: 'Спина',
  'upper legs': 'Ноги',
  shoulders: 'Плечи',
  'upper arms': 'Руки',
  waist: 'Пресс и кор',
  'lower legs': 'Голени',
  'lower arms': 'Предплечья',
  neck: 'Шея',
  cardio: 'Кардио',
};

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

export const EQUIPMENT_LABELS: Record<string, string> = {
  barbell: 'Штанга',
  dumbbell: 'Гантели',
  'body weight': 'Свой вес',
  cable: 'Блок',
  'leverage machine': 'Тренажёр',
  'smith machine': 'Смит',
  'ez barbell': 'EZ-штанга',
  kettlebell: 'Гиря',
  band: 'Резинка',
  'resistance band': 'Эспандер',
  weighted: 'С отягощением',
  'stability ball': 'Фитбол',
  'medicine ball': 'Медбол',
  'sled machine': 'Платформа',
  'trap bar': 'Трап-гриф',
  'olympic barbell': 'Олимпийская штанга',
  assisted: 'С поддержкой',
  'bosu ball': 'Босу',
  'stationary bike': 'Велотренажёр',
  'elliptical machine': 'Эллипс',
  'skierg machine': 'SkiErg',
  'stepmill machine': 'Степпер',
  'upper body ergometer': 'Ручной эргометр',
  rope: 'Канат',
  roller: 'Ролик',
  'wheel roller': 'Колесо для пресса',
  hammer: 'Кувалда',
  tire: 'Покрышка',
};

export const TARGET_LABELS: Record<string, string> = {
  abdominals: 'Пресс',
  abductors: 'Отводящие мышцы',
  abs: 'Пресс',
  adductors: 'Приводящие мышцы',
  'ankle stabilizers': 'Стабилизаторы голеностопа',
  ankles: 'Голеностопы',
  back: 'Спина',
  biceps: 'Бицепс',
  brachialis: 'Плечевая мышца',
  calves: 'Икры',
  'cardiovascular system': 'Сердечно-сосудистая',
  chest: 'Грудь',
  core: 'Кор',
  deltoids: 'Дельты',
  delts: 'Дельты',
  feet: 'Стопы',
  forearms: 'Предплечья',
  glutes: 'Ягодицы',
  'grip muscles': 'Мышцы хвата',
  groin: 'Пахи',
  hamstrings: 'Бицепс бедра',
  hands: 'Кисти',
  'hip flexors': 'Сгибатели бедра',
  'inner thighs': 'Внутренняя поверхность бёдер',
  'latissimus dorsi': 'Широчайшие',
  lats: 'Широчайшие',
  'levator scapulae': 'Мышца, поднимающая лопатку',
  'lower abs': 'Нижний пресс',
  'lower back': 'Поясница',
  obliques: 'Косые мышцы',
  pectorals: 'Грудные',
  quadriceps: 'Квадрицепсы',
  quads: 'Квадрицепсы',
  'rear deltoids': 'Задние дельты',
  rhomboids: 'Ромбовидные',
  'rotator cuff': 'Вращательная манжета',
  'serratus anterior': 'Передняя зубчатая',
  shins: 'Голени',
  shoulders: 'Плечи',
  soleus: 'Камбаловидная',
  spine: 'Разгибатели спины',
  sternocleidomastoid: 'Грудино-ключично-сосцевидная',
  trapezius: 'Трапеции',
  traps: 'Трапеции',
  triceps: 'Трицепс',
  'upper back': 'Верх спины',
  'upper chest': 'Верх груди',
  'wrist extensors': 'Разгибатели запястья',
  'wrist flexors': 'Сгибатели запястья',
  wrists: 'Запястья',
};

export function categoryLabel(value: string) {
  return CATEGORY_LABELS[value] ?? capitalizeWords(value);
}

export function equipmentLabel(value: string) {
  return EQUIPMENT_LABELS[value] ?? capitalizeWords(value);
}

export function targetLabel(value: string) {
  return TARGET_LABELS[value] ?? capitalizeWords(value);
}

export function exerciseDisplayName(exercise: Pick<Exercise, 'name' | 'nameRu' | 'aliasRu'>) {
  if (exercise.nameRu) return capitalize(exercise.nameRu);
  if (exercise.aliasRu) return capitalize(exercise.aliasRu);
  if (/[а-яё]/i.test(exercise.name)) return capitalize(exercise.name);
  return capitalizeWords(exercise.name);
}

export function exerciseMeta(exercise: Pick<Exercise, 'equipment' | 'target'>) {
  return `${equipmentLabel(exercise.equipment)} · ${targetLabel(exercise.target)}`;
}
