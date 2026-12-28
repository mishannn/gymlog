import { beforeEach, describe, expect, it } from 'vitest';
import { db, clearAllData } from './db';
import {
  addMealItem,
  createFoodItem,
  createFoodItemAndAddToMeal,
  createMeal,
  deleteMeal,
  deleteMealItem,
  FoodItemConflictError,
  setFoodItemActive,
  updateFoodItem,
  updateMealFields,
  updateMealItem,
} from './repo';
import { exportMealsCsv } from './transfer';

describe('nutrition local data', () => {
  beforeEach(async () => {
    await clearAllData();
  });

  it('creates foods, normalizes duplicates and validates units', async () => {
    const curd = await createFoodItem({ name: '  Творог ', defaultUnit: 'g' });
    expect(curd.name).toBe('Творог');
    expect(curd.normalizedName).toBe('творог');

    await expect(
      createFoodItem({ name: 'творог', defaultUnit: 'g' }),
    ).rejects.toBeInstanceOf(FoodItemConflictError);

    const updated = await updateFoodItem(curd.id, { name: 'Творог 5%', defaultUnit: 'ml' });
    expect(updated.normalizedName).toBe('творог 5%');
    expect(updated.defaultUnit).toBe('ml');

    const archived = await setFoodItemActive(curd.id, false);
    expect(archived?.isActive).toBe(false);
    const restored = await setFoodItemActive(curd.id, true);
    expect(restored?.isActive).toBe(true);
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
      amount: 150,
    });
    expect(first.created).toBe(true);
    expect(first.item.amount).toBe(150);
    expect(first.item.unit).toBe('g');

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

  it('keeps archived foods in history and exports meal CSV', async () => {
    const meal = await createMeal({ date: '2026-12-28', mealType: 'dinner', note: 'Ужин' });
    const added = await createFoodItemAndAddToMeal(meal.id, {
      name: 'Молоко',
      defaultUnit: 'ml',
      amount: 250,
    });
    await setFoodItemActive(added.foodItem.id, false);

    const food = await db.foodItems.get(added.foodItem.id);
    expect(food?.isActive).toBe(false);

    const exported = await exportMealsCsv();
    expect(exported.meals).toBe(1);
    expect(exported.items).toBe(1);
    expect(exported.filename).toMatch(/^gymlog-meals-/);
    expect(exported.content).toContain('Молоко');
    expect(exported.content).toContain('250');
    expect(exported.content).toContain('ml');
  });
});
