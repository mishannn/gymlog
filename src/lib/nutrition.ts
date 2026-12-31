import type { FoodItem, FoodNutrients, FoodUnit, Meal, MealItem, MealType } from './types';
import { formatNumber } from './utils';
import { getLocale, t } from './i18n';

export const FOOD_UNITS: readonly FoodUnit[] = ['g', 'ml', 'pcs'];
export const MEAL_TYPES: readonly MealType[] = ['breakfast', 'lunch', 'dinner', 'snack'];
export const FOOD_MACRO_KEYS = ['protein', 'fat', 'carbs'] as const;
export const FOOD_NUTRIENT_KEYS = ['calories', ...FOOD_MACRO_KEYS] as const;
export type FoodMacroKey = (typeof FOOD_MACRO_KEYS)[number];
export type FoodNutrientKey = (typeof FOOD_NUTRIENT_KEYS)[number];

export const MAX_FOOD_NAME_LENGTH = 120;
export const MAX_FOOD_AMOUNT = 100_000;
export const MAX_FOOD_CALORIES = 10_000;
export const MAX_FOOD_MACRO = 1_000;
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

export function isValidFoodNutrient(key: FoodNutrientKey, value: number) {
  const max = key === 'calories' ? MAX_FOOD_CALORIES : MAX_FOOD_MACRO;
  return Number.isFinite(value) && value >= 0 && value <= max;
}

export function isValidFoodCalories(value: number) {
  return isValidFoodNutrient('calories', value);
}

export function isValidFoodMacro(value: number) {
  return isValidFoodNutrient('protein', value);
}

export function foodUnitLabel(unit: FoodUnit) {
  return t(`nutrition.unit.${unit}` as Parameters<typeof t>[0]);
}

export function mealTypeLabel(type: MealType) {
  return t(`nutrition.type.${type}` as Parameters<typeof t>[0]);
}

export function nutrientLabel(key: FoodNutrientKey) {
  return t(`nutrition.${key}` as Parameters<typeof t>[0]);
}

export function macroShortLabel(key: FoodMacroKey) {
  return t(`nutrition.${key}Short` as Parameters<typeof t>[0]);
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

export function normalizeFoodNutrient(value: number) {
  return Math.round(value * 10) / 10;
}

export function normalizeFoodCalories(value: number) {
  return normalizeFoodNutrient(value);
}

export function nutrientBasisShort(key: FoodNutrientKey, unit: FoodUnit) {
  if (unit === 'pcs') {
    return t(key === 'calories' ? 'nutrition.kcalPerPiece' : 'nutrition.macroPerPiece');
  }
  const params = { unit: foodUnitLabel(unit) };
  return t(key === 'calories' ? 'nutrition.kcalPer100' : 'nutrition.macroPer100', params);
}

export function caloriesBasisShort(unit: FoodUnit) {
  return nutrientBasisShort('calories', unit);
}

export function caloriesBasisLong(unit: FoodUnit) {
  return unit === 'pcs'
    ? t('nutrition.kcalPerPieceLong')
    : t('nutrition.kcalPer100Long', { unit: foodUnitLabel(unit) });
}

export function formatNutrient(key: FoodNutrientKey, value: number, approximate = false) {
  if (key === 'calories') {
    return t(approximate ? 'nutrition.caloriesApprox' : 'nutrition.caloriesValue', {
      value: formatNumber(Math.round(value), 0),
    });
  }
  const rounded = formatNumber(normalizeFoodNutrient(value), 1);
  return t(approximate ? 'nutrition.macroApprox' : 'nutrition.macroValue', { value: rounded });
}

export function formatCalories(value: number, approximate = false) {
  return formatNutrient('calories', value, approximate);
}

export function formatMacros(
  values: Partial<Record<FoodMacroKey, number | null | undefined>>,
  approximate = false,
) {
  return FOOD_MACRO_KEYS.flatMap((key) => {
    const value = values[key];
    return value === null || value === undefined
      ? []
      : [`${macroShortLabel(key)} ${formatNutrient(key, value, approximate)}`];
  }).join(' · ');
}

export function foodCaloriesMeta(food: Pick<FoodItem, 'calories' | 'defaultUnit'>) {
  if (food.calories === undefined) return foodUnitLabel(food.defaultUnit);
  return `${formatNumber(food.calories, 1)} ${caloriesBasisShort(food.defaultUnit)}`;
}

export function foodNutritionMeta(
  food: Pick<FoodItem, 'defaultUnit' | FoodNutrientKey>,
) {
  const macros = formatMacros(food);
  if (food.calories === undefined) {
    return macros ? `${foodUnitLabel(food.defaultUnit)} · ${macros}` : foodUnitLabel(food.defaultUnit);
  }
  const calories = foodCaloriesMeta(food);
  return macros ? `${calories} · ${macros}` : calories;
}

export function foodNutrientInputValue(value: number | undefined) {
  if (value === undefined) return '';
  const text = String(value);
  return getLocale() === 'ru' ? text.replace('.', ',') : text;
}

export function foodCaloriesInputValue(value: number | undefined) {
  return foodNutrientInputValue(value);
}

export function parseFoodNutrientInput(
  key: FoodNutrientKey,
  value: string,
): { ok: true; value: number | undefined } | { ok: false } {
  const trimmed = value.trim();
  if (!trimmed) return { ok: true, value: undefined };
  const parsed = Number(trimmed.replace(/\s+/g, '').replace(',', '.'));
  if (!isValidFoodNutrient(key, parsed)) return { ok: false };
  return { ok: true, value: normalizeFoodNutrient(parsed) };
}

export function parseFoodCaloriesInput(
  value: string,
): { ok: true; value: number | undefined } | { ok: false } {
  return parseFoodNutrientInput('calories', value);
}

export function parseFoodNutrientInputs(
  values: Partial<Record<FoodNutrientKey, string>>,
): { ok: true; values: FoodNutrients } | { ok: false; nutrient: FoodNutrientKey } {
  const parsed: FoodNutrients = {};
  for (const key of FOOD_NUTRIENT_KEYS) {
    const result = parseFoodNutrientInput(key, values[key] ?? '');
    if (!result.ok) return { ok: false, nutrient: key };
    if (result.value !== undefined) parsed[key] = result.value;
  }
  return { ok: true, values: parsed };
}

/**
 * A nutrient value for a logged meal item. A mismatch between the catalog
 * default unit and the item unit has no density/conversion data, so it is unknown.
 */
export function mealItemNutrient(
  food: Pick<FoodItem, FoodNutrientKey | 'defaultUnit'> | undefined,
  amount: number,
  unit: FoodUnit,
  key: FoodNutrientKey,
): number | null {
  const value = food?.[key];
  if (!food || value === undefined || food.defaultUnit !== unit) return null;
  const factor = unit === 'pcs' ? amount : amount / 100;
  return normalizeFoodNutrient(value * factor);
}

export function mealItemCalories(
  food: Pick<FoodItem, 'calories' | 'defaultUnit'> | undefined,
  amount: number,
  unit: FoodUnit,
): number | null {
  return mealItemNutrient(food, amount, unit, 'calories');
}

export function mealItemNutrition(
  food: Pick<FoodItem, FoodNutrientKey | 'defaultUnit'> | undefined,
  amount: number,
  unit: FoodUnit,
): Record<FoodNutrientKey, number | null> {
  return {
    calories: mealItemNutrient(food, amount, unit, 'calories'),
    protein: mealItemNutrient(food, amount, unit, 'protein'),
    fat: mealItemNutrient(food, amount, unit, 'fat'),
    carbs: mealItemNutrient(food, amount, unit, 'carbs'),
  };
}

export function formatMealItemNutrition(
  food: Pick<FoodItem, FoodNutrientKey | 'defaultUnit'> | undefined,
  amount: number,
  unit: FoodUnit,
) {
  const values = mealItemNutrition(food, amount, unit);
  const macros = formatMacros(values);
  if (values.calories !== null) {
    const calories = formatCalories(values.calories);
    return macros ? `${calories} · ${macros}` : calories;
  }
  if (macros) return macros;
  return food?.calories !== undefined
    ? foodCaloriesMeta(food)
    : t('nutrition.caloriesUnknown');
}

export interface MealNutrientSummary {
  total: number | null;
  incomplete: boolean;
  knownCount: number;
  unknownCount: number;
}

export type MealNutritionSummary = Record<FoodNutrientKey, MealNutrientSummary>;

export type MealCaloriesSummary = MealNutrientSummary;

export function summarizeMealNutrition(
  items: ReadonlyArray<
    Pick<MealItem, 'foodItemId' | 'amount' | 'unit'> & {
      foodSnapshot?: Pick<FoodItem, FoodNutrientKey | 'defaultUnit'>;
    }
  >,
  foods: ReadonlyMap<string, Pick<FoodItem, FoodNutrientKey | 'defaultUnit'>>,
): MealNutritionSummary {
  const totals: Record<FoodNutrientKey, number> = { calories: 0, protein: 0, fat: 0, carbs: 0 };
  const known: Record<FoodNutrientKey, number> = { calories: 0, protein: 0, fat: 0, carbs: 0 };
  const unknown: Record<FoodNutrientKey, number> = { calories: 0, protein: 0, fat: 0, carbs: 0 };
  for (const item of items) {
    const food = item.foodSnapshot ?? foods.get(item.foodItemId);
    for (const key of FOOD_NUTRIENT_KEYS) {
      const value = mealItemNutrient(food, item.amount, item.unit, key);
      if (value === null) unknown[key] += 1;
      else {
        known[key] += 1;
        totals[key] += value;
      }
    }
  }
  const summary = {} as MealNutritionSummary;
  for (const key of FOOD_NUTRIENT_KEYS) {
    summary[key] = {
      total: known[key] > 0 ? normalizeFoodNutrient(totals[key]) : null,
      incomplete: unknown[key] > 0,
      knownCount: known[key],
      unknownCount: unknown[key],
    };
  }
  return summary;
}

export function summarizeMealCalories(
  items: ReadonlyArray<Pick<MealItem, 'foodItemId' | 'amount' | 'unit'>>,
  foods: ReadonlyMap<string, Pick<FoodItem, 'calories' | 'defaultUnit'>>,
): MealCaloriesSummary {
  return summarizeMealNutrition(items, foods).calories;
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
