"""Serialization and nutrition calculations shared by MCP, HTTP and sync."""

from __future__ import annotations

from collections.abc import Mapping

from .models import FoodItem, Meal, MealItem
from .validation import NUTRIENT_KEYS, round_half_away


def _nullable_float(value):
    return None if value is None else float(value)


def _nullable_string(value):
    if value is None or value == "":
        return None
    return value


def add_nutrients(target: dict, food: FoodItem) -> dict:
    for key in NUTRIENT_KEYS:
        target[key] = _nullable_float(getattr(food, key, None))
    return target


def food_snapshot_from_food(food: FoodItem) -> dict:
    """Build a diary snapshot from the current food catalog row."""
    return {
        "id": food.id,
        "name": food.name,
        "normalizedName": food.normalized_name,
        "defaultUnit": food.default_unit,
        "calories": _nullable_float(food.calories),
        "protein": _nullable_float(food.protein),
        "fat": _nullable_float(food.fat),
        "carbs": _nullable_float(food.carbs),
    }


def _stored_snapshot(item: MealItem) -> dict | None:
    snapshot = getattr(item, "snapshot", None)
    if isinstance(snapshot, Mapping):
        return dict(snapshot)
    return None


def food_item_value(food: FoodItem) -> dict:
    """MCP/HTTP catalog value (snake_case, without tombstone flag)."""
    return add_nutrients(
        {
            "id": food.id,
            "name": food.name,
            "normalized_name": food.normalized_name,
            "default_unit": food.default_unit,
            "created_at": food.created_at,
            "updated_at": food.updated_at,
        },
        food,
    )


def food_item_sync_value(food: FoodItem) -> dict:
    """Sync-state catalog value (camelCase, including tombstone flag)."""
    return add_nutrients(
        {
            "id": food.id,
            "name": food.name,
            "normalizedName": food.normalized_name,
            "defaultUnit": food.default_unit,
            "isActive": food.is_active,
            "createdAt": food.created_at,
            "updatedAt": food.updated_at,
        },
        food,
    )


def food_item_ref(food: FoodItem) -> dict:
    return add_nutrients(
        {
            "id": food.id,
            "name": food.name,
            "defaultUnit": food.default_unit,
        },
        food,
    )


def meal_value(meal: Meal) -> dict:
    return {
        "id": meal.id,
        "date": meal.date,
        "time": _nullable_string(meal.time),
        "mealType": meal.meal_type,
        "note": _nullable_string(meal.note),
        "createdAt": meal.created_at,
        "updatedAt": meal.updated_at,
        "deletedAt": meal.deleted_at,
        "source": meal.source,
    }


def meal_item_nutrient(food: FoodItem | None, item: MealItem, key: str) -> float | None:
    if food is not None:
        default_unit = food.default_unit
        raw = getattr(food, key, None)
    else:
        snapshot = _stored_snapshot(item)
        if snapshot is None:
            return None
        default_unit = snapshot.get("defaultUnit")
        raw = snapshot.get(key)
    if default_unit != item.unit or raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    amount = float(item.amount)
    factor = amount if item.unit == "pcs" else amount / 100.0
    return round_half_away(value * factor, 1)


def meal_item_calories(food: FoodItem | None, item: MealItem) -> float | None:
    return meal_item_nutrient(food, item, "calories")


def meal_item_nutrition(food: FoodItem | None, item: MealItem) -> dict[str, float | None]:
    return {key: meal_item_nutrient(food, item, key) for key in NUTRIENT_KEYS}


def meal_item_value(item: MealItem, food: FoodItem | None) -> dict:
    snapshot = _stored_snapshot(item)
    if snapshot is None and food is not None:
        snapshot = food_snapshot_from_food(food)
    if food is not None:
        ref = food_item_ref(food)
    elif snapshot is not None:
        ref = {
            "id": snapshot.get("id") or item.food_id,
            "name": snapshot.get("name") or item.food_id,
            "defaultUnit": snapshot.get("defaultUnit") or item.unit,
            **{key: snapshot.get(key) for key in NUTRIENT_KEYS},
        }
    else:
        ref = {
            "id": item.food_id,
            "name": item.food_id,
            "defaultUnit": item.unit,
            **{key: None for key in NUTRIENT_KEYS},
        }
    out = {
        "id": item.id,
        "mealId": item.meal_id,
        "foodItemId": item.food_id,
        "foodItem": ref,
        "foodSnapshot": snapshot,
        "position": item.position,
        "amount": item.amount,
        "unit": item.unit,
        "createdAt": item.created_at,
        "updatedAt": item.updated_at,
        "deletedAt": item.deleted_at,
    }
    for key in NUTRIENT_KEYS:
        out[key] = meal_item_nutrient(food, item, key)
    return out


def assemble_meal_bundles(user_id, meals, include_deleted: bool = False) -> list[dict]:
    """Return meal bundles with items, food refs, totals and _complete flags."""
    meals = list(meals)
    if not meals:
        return []

    meal_ids = [meal.id for meal in meals]
    items_qs = MealItem.objects.filter(meal_id__in=meal_ids)
    if not include_deleted:
        items_qs = items_qs.filter(deleted_at__isnull=True)
    all_items = list(items_qs)

    food_ids = {item.food_id for item in all_items}
    foods = FoodItem.objects.in_bulk(food_ids) if food_ids else {}

    items_by_meal: dict[str, list[MealItem]] = {}
    for item in all_items:
        items_by_meal.setdefault(item.meal_id, []).append(item)

    bundles: list[dict] = []
    for meal in meals:
        items = items_by_meal.get(meal.id, [])
        items.sort(key=lambda item: (item.position, item.created_at))

        out_items = []
        active_items = 0
        known = {key: 0 for key in NUTRIENT_KEYS}
        totals = {key: 0.0 for key in NUTRIENT_KEYS}

        for item in items:
            food = foods.get(item.food_id)
            out_items.append(meal_item_value(item, food))
            if item.deleted_at is not None:
                continue
            active_items += 1
            for key in NUTRIENT_KEYS:
                value = meal_item_nutrient(food, item, key)
                if value is not None:
                    known[key] += 1
                    totals[key] += value

        bundle: dict = {"meal": meal_value(meal), "items": out_items}
        for key in NUTRIENT_KEYS:
            bundle[key] = round_half_away(totals[key], 1) if known[key] > 0 else None
            bundle[key + "_complete"] = active_items > 0 and known[key] == active_items
        bundles.append(bundle)
    return bundles
