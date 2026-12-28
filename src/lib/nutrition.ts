import type { FoodUnit, Meal, MealType } from './types';
import { formatNumber } from './utils';
import { t } from './i18n';

export const FOOD_UNITS: readonly FoodUnit[] = ['g', 'ml', 'pcs'];
export const MEAL_TYPES: readonly MealType[] = ['breakfast', 'lunch', 'dinner', 'snack'];

export const MAX_FOOD_NAME_LENGTH = 120;
export const MAX_FOOD_AMOUNT = 100_000;
export const MAX_MEAL_NOTE_LENGTH = 2000;

export function normalizeFoodName(value: string) {
  return value
    .trim()
    .toLowerCase()
    .replace(/ё/g, 'е')
    .replace(/\s+/g, ' ');
}

export function isFoodUnit(value: unknown): value is FoodUnit {
  return value === 'g' || value === 'ml' || value === 'pcs';
}

export function isMealType(value: unknown): value is MealType {
  return value === 'breakfast' || value === 'lunch' || value === 'dinner' || value === 'snack';
}

export function isValidFoodAmount(value: number) {
  return Number.isFinite(value) && value > 0 && value <= MAX_FOOD_AMOUNT;
}

export function foodUnitLabel(unit: FoodUnit) {
  return t(`nutrition.unit.${unit}` as Parameters<typeof t>[0]);
}

export function mealTypeLabel(type: MealType) {
  return t(`nutrition.type.${type}` as Parameters<typeof t>[0]);
}

export function formatFoodQuantity(amount: number, unit: FoodUnit) {
  return t('nutrition.quantity', {
    amount: formatNumber(amount, 2),
    unit: foodUnitLabel(unit),
  });
}

export function normalizeFoodAmount(value: number) {
  return Math.round(value * 100) / 100;
}

export function mealTypeForTime(value: Date = new Date()): MealType {
  const hour = value.getHours();
  if (hour >= 5 && hour < 11) return 'breakfast';
  if (hour >= 11 && hour < 16) return 'lunch';
  if (hour >= 16 && hour < 22) return 'dinner';
  return 'snack';
}

export function currentTimeValue(value: Date = new Date()) {
  return `${String(value.getHours()).padStart(2, '0')}:${String(value.getMinutes()).padStart(2, '0')}`;
}

export function mealTimeLabel(meal: Pick<Meal, 'time'>) {
  return meal.time;
}

export function sortFoodItemsByName<T extends { name: string }>(items: T[], locale: 'ru' | 'en') {
  return items.sort((a, b) => a.name.localeCompare(b.name, locale === 'ru' ? 'ru' : 'en'));
}

export function findMatchingFoodItem<T extends { normalizedName: string }>(
  items: T[],
  name: string,
) {
  const normalized = normalizeFoodName(name);
  return items.find((item) => item.normalizedName === normalized);
}
