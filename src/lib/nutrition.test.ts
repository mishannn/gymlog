import { beforeEach, describe, expect, it } from 'vitest';
import { db, clearAllData } from './db';
import {
  addMealItem,
  createFoodItem,
  createFoodItemAndAddToMeal,
  createMeal,
  deleteFoodItem,
  deleteMeal,
  deleteMealItem,
  FoodItemConflictError,
  updateFoodItem,
  updateMealFields,
  updateMealItem,
} from './repo';
import { exportMealsCsv } from './transfer';
import {
  formatCalories,
  mealItemCalories,
  summarizeMealCalories,
} from './nutrition';

describe('nutrition local data', () => {
  beforeEach(async () => {
    await clearAllData();
  });

  it('creates foods, normalizes duplicates and validates units and calories', async () => {
    const curd = await createFoodItem({ name: '  Творог ', defaultUnit: 'g', calories: 121 });
    expect(curd.name).toBe('Творог');
    expect(curd.normalizedName).toBe('творог');
    expect(curd.calories).toBe(121);

    await expect(
      createFoodItem({ name: 'творог', defaultUnit: 'g' }),
    ).rejects.toBeInstanceOf(FoodItemConflictError);
    await expect(
      createFoodItem({ name: 'Неверно', defaultUnit: 'g', calories: -1 }),
    ).rejects.toThrow('INVALID_FOOD_CALORIES');

    const updated = await updateFoodItem(curd.id, {
      name: 'Творог 5%',
      defaultUnit: 'ml',
      calories: 102.46,
    });
    expect(updated.normalizedName).toBe('творог 5%');
    expect(updated.defaultUnit).toBe('ml');
    expect(updated.calories).toBe(102.5);
    const cleared = await updateFoodItem(curd.id, { name: 'Творог 5%', defaultUnit: 'ml' });
    expect(cleared.calories).toBeUndefined();

    const deleted = await deleteFoodItem(curd.id);
    expect(deleted?.isActive).toBe(false);
    await expect(
      updateFoodItem(curd.id, { name: 'Творог 5%', defaultUnit: 'ml' }),
    ).rejects.toThrow('FOOD_ITEM_NOT_FOUND');
    const recreated = await createFoodItem({
      name: 'Творог 5%',
      defaultUnit: 'g',
      calories: 100,
    });
    expect(recreated.id).toBe(curd.id);
    expect(recreated.isActive).toBe(true);
    expect(recreated.calories).toBe(100);
  });

  it('creates a food item and meal item atomically, then edits the amount', async () => {
    const meal = await createMeal({
      date: '2026-12-28',
      time: '09:15',
      mealType: 'breakfast',
    });

    const first = await createFoodItemAndAddToMeal(meal.id, {
      name: 'Гречка',
      defaultUnit: 'g',
      calories: 343,
      amount: 150,
    });
    expect(first.created).toBe(true);
    expect(first.item.amount).toBe(150);
    expect(first.item.unit).toBe('g');
    expect(first.foodItem.calories).toBe(343);

    const second = await createFoodItemAndAddToMeal(meal.id, {
      name: '  гречка ',
      defaultUnit: 'g',
      amount: 180.555,
    });
    expect(second.created).toBe(false);
    expect(second.foodItem.id).toBe(first.foodItem.id);
    expect(second.item.amount).toBe(180.56);

    await updateMealItem(first.item.id, 0.5, 'pcs');
    const changed = await db.mealItems.get(first.item.id);
    expect(changed?.amount).toBe(0.5);
    expect(changed?.unit).toBe('pcs');

    const egg = await createFoodItem({ name: 'Яйцо', defaultUnit: 'pcs' });
    await addMealItem(meal.id, egg.id, 2, 'pcs');
    // The same food in one meal is updated rather than duplicated.
    await addMealItem(meal.id, egg.id, 3, 'pcs');
    const items = await db.mealItems.where('mealId').equals(meal.id).toArray();
    expect(items).toHaveLength(2);
    expect(items.find((item) => item.foodItemId === egg.id)?.amount).toBe(3);

    await updateMealFields(meal.id, { mealType: 'lunch', note: 'Дома' });
    await updateMealFields(meal.id, { time: '' });
    const updatedMeal = await db.meals.get(meal.id);
    expect(updatedMeal?.mealType).toBe('lunch');
    expect(updatedMeal?.note).toBe('Дома');
    expect(updatedMeal?.time).toBeUndefined();

    await deleteMealItem(first.item.id);
    expect(await db.mealItems.where('mealId').equals(meal.id).count()).toBe(1);

    await deleteMeal(meal.id);
    expect(await db.meals.get(meal.id)).toBeUndefined();
    expect(await db.mealItems.where('mealId').equals(meal.id).count()).toBe(0);
    // The catalog item survives meal deletion.
    expect(await db.foodItems.get(first.foodItem.id)).toBeDefined();
  });

  it('keeps deleted foods in history and exports meal CSV', async () => {
    const meal = await createMeal({ date: '2026-12-28', mealType: 'dinner', note: 'Ужин' });
    const added = await createFoodItemAndAddToMeal(meal.id, {
      name: 'Молоко',
      defaultUnit: 'ml',
      calories: 60,
      amount: 250,
    });
    await deleteFoodItem(added.foodItem.id);

    const food = await db.foodItems.get(added.foodItem.id);
    expect(food?.isActive).toBe(false);

    const exported = await exportMealsCsv();
    expect(exported.meals).toBe(1);
    expect(exported.items).toBe(1);
    expect(exported.filename).toMatch(/^gymlog-meals-/);
    expect(exported.content).toContain('Молоко');
    expect(exported.content).toContain('250');
    expect(exported.content).toContain('ml');
    expect(exported.content).toContain('150');
  });

  it('calculates item and meal calories by unit without converting across units', () => {
    const buckwheat = { calories: 343, defaultUnit: 'g' as const };
    const egg = { calories: 70, defaultUnit: 'pcs' as const };
    const milk = { calories: 60, defaultUnit: 'ml' as const };
    const unknown = { defaultUnit: 'g' as const };

    expect(mealItemCalories(buckwheat, 150, 'g')).toBe(514.5);
    expect(mealItemCalories(egg, 2, 'pcs')).toBe(140);
    expect(mealItemCalories(milk, 250, 'ml')).toBe(150);
    expect(mealItemCalories(buckwheat, 150, 'pcs')).toBeNull();
    expect(mealItemCalories(unknown, 100, 'g')).toBeNull();

    const foods = new Map<string, { calories?: number; defaultUnit: 'g' | 'ml' | 'pcs' }>([
      ['buckwheat', buckwheat],
      ['egg', egg],
      ['unknown', unknown],
    ]);
    const summary = summarizeMealCalories(
      [
        { foodItemId: 'buckwheat', amount: 150, unit: 'g' },
        { foodItemId: 'egg', amount: 2, unit: 'pcs' },
      ],
      foods,
    );
    expect(summary).toEqual({
      total: 654.5,
      incomplete: false,
      knownCount: 2,
      unknownCount: 0,
    });
    const partial = summarizeMealCalories(
      [
        { foodItemId: 'buckwheat', amount: 100, unit: 'g' },
        { foodItemId: 'unknown', amount: 50, unit: 'g' },
      ],
      foods,
    );
    expect(partial.total).toBe(343);
    expect(partial.incomplete).toBe(true);
    expect(summarizeMealCalories([], foods).total).toBeNull();
    expect(formatCalories(654.5)).toMatch(/655/);
    expect(formatCalories(654.5, true)).toMatch(/≈/);
  });
});
