import type { FoodItem, FoodUnit, Meal, MealItem, MealType } from './types';
import { formatNumber } from './utils';
import { getLocale, t } from './i18n';

export const FOOD_UNITS: readonly FoodUnit[] = ['g', 'ml', 'pcs'];
export const MEAL_TYPES: readonly MealType[] = ['breakfast', 'lunch', 'dinner', 'snack'];

export const MAX_FOOD_NAME_LENGTH = 120;
export const MAX_FOOD_AMOUNT = 100_000;
export const MAX_FOOD_CALORIES = 10_000;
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

export function isValidFoodCalories(value: number) {
  return Number.isFinite(value) && value >= 0 && value <= MAX_FOOD_CALORIES;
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

export function normalizeFoodCalories(value: number) {
  return Math.round(value * 10) / 10;
}

export function caloriesBasisShort(unit: FoodUnit) {
  return unit === 'pcs'
    ? t('nutrition.kcalPerPiece')
    : t('nutrition.kcalPer100', { unit: foodUnitLabel(unit) });
}

export function caloriesBasisLong(unit: FoodUnit) {
  return unit === 'pcs'
    ? t('nutrition.kcalPerPieceLong')
    : t('nutrition.kcalPer100Long', { unit: foodUnitLabel(unit) });
}

export function formatCalories(value: number, approximate = false) {
  const rounded = Math.round(value);
  return t(approximate ? 'nutrition.caloriesApprox' : 'nutrition.caloriesValue', {
    value: formatNumber(rounded, 0),
  });
}

export function foodCaloriesMeta(food: Pick<FoodItem, 'calories' | 'defaultUnit'>) {
  if (food.calories === undefined) return foodUnitLabel(food.defaultUnit);
  return `${formatNumber(food.calories, 1)} ${caloriesBasisShort(food.defaultUnit)}`;
}

export function foodCaloriesInputValue(value: number | undefined) {
  if (value === undefined) return '';
  const text = String(value);
  return getLocale() === 'ru' ? text.replace('.', ',') : text;
}

export function parseFoodCaloriesInput(
  value: string,
): { ok: true; value: number | undefined } | { ok: false } {
  const trimmed = value.trim();
  if (!trimmed) return { ok: true, value: undefined };
  const parsed = Number(trimmed.replace(/\s+/g, '').replace(',', '.'));
  if (!isValidFoodCalories(parsed)) return { ok: false };
  return { ok: true, value: normalizeFoodCalories(parsed) };
}

/**
 * Calories for a logged meal item. A mismatch between the catalog default
 * unit and the item unit has no density/conversion data, so it is unknown.
 */
export function mealItemCalories(
  food: Pick<FoodItem, 'calories' | 'defaultUnit'> | undefined,
  amount: number,
  unit: FoodUnit,
): number | null {
  if (!food || food.calories === undefined || food.defaultUnit !== unit) return null;
  const factor = unit === 'pcs' ? amount : amount / 100;
  return normalizeFoodCalories(food.calories * factor);
}

export interface MealCaloriesSummary {
  total: number | null;
  incomplete: boolean;
  knownCount: number;
  unknownCount: number;
}

export function summarizeMealCalories(
  items: ReadonlyArray<Pick<MealItem, 'foodItemId' | 'amount' | 'unit'>>,
  foods: ReadonlyMap<string, Pick<FoodItem, 'calories' | 'defaultUnit'>>,
): MealCaloriesSummary {
  let total = 0;
  let knownCount = 0;
  let unknownCount = 0;
  for (const item of items) {
    const calories = mealItemCalories(foods.get(item.foodItemId), item.amount, item.unit);
    if (calories === null) {
      unknownCount += 1;
    } else {
      knownCount += 1;
      total += calories;
    }
  }
  return {
    total: knownCount > 0 ? normalizeFoodCalories(total) : null,
    incomplete: unknownCount > 0,
    knownCount,
    unknownCount,
  };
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
