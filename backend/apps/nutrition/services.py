"""Public nutrition domain API used by HTTP, MCP, sync and account cleanup."""

from __future__ import annotations

from django.db import transaction

from .catalog import (
    create_food_item,
    create_food_item_and_add_to_meal,
    delete_food_item,
    food_item_snapshot,
    food_item_uses,
    list_food_items,
    resolve_food_item,
    restore_food_item_snapshot,
    search_food_items,
    undo_create_food_item,
    update_food_item,
)
from .meals import (
    add_meal_item,
    delete_meal,
    delete_meal_item,
    get_meal,
    hard_delete_meal,
    latest_meal,
    list_meals,
    log_meal,
    meal_snapshot,
    restore_meal_snapshot,
    soft_delete_meal,
    update_meal,
    update_meal_item,
    user_today,
)
from .models import FoodItem, FoodUnit, Meal, MealItem, MealType
from .serialization import (
    add_nutrients,
    assemble_meal_bundles,
    food_item_ref,
    food_item_sync_value,
    food_item_value,
    meal_item_calories,
    meal_item_nutrient,
    meal_item_nutrition,
    meal_item_value,
    meal_value,
)
from .sync import (
    apply_sync_nutrition,
    get_sync_state,
    nutrition_sync_state,
    sync_nutrition,
)
from .validation import (
    MAX_AMOUNT,
    MAX_CALORIES,
    MAX_FOOD_NAME_LENGTH,
    MAX_MACRO,
    MAX_MEAL_ITEMS,
    MAX_NOTE_LENGTH,
    NUTRIENT_KEYS,
    apply_nutrient_patch,
    collect_nutrient_patch,
    food_nutrients,
    is_date_key,
    normalize_food_name,
    parse_nutrient_patch,
    user_id_of,
    valid_meal_type,
    valid_time,
    valid_unit,
    validate_amount,
    validate_name,
    validate_note,
    validate_nutrient,
)


def delete_user_nutrition_data(user_id) -> dict:
    """Remove every nutrition row owned by the user (meals -> items -> foods).

    Call from account deletion inside its outer transaction, or standalone.
    Returns deleted row counts for observability/tests.
    """
    uid = user_id_of(user_id)
    with transaction.atomic():
        items_deleted, _ = MealItem.objects.filter(meal__owner_id=uid).delete()
        meals_deleted, _ = Meal.objects.filter(owner_id=uid).delete()
        foods_deleted, _ = FoodItem.objects.filter(owner_id=uid).delete()
    return {
        "meal_items": items_deleted,
        "meals": meals_deleted,
        "food_items": foods_deleted,
    }


cleanup_user_nutrition = delete_user_nutrition_data

__all__ = [
    # models/constants
    "FoodItem",
    "FoodUnit",
    "Meal",
    "MealItem",
    "MealType",
    "MAX_AMOUNT",
    "MAX_CALORIES",
    "MAX_FOOD_NAME_LENGTH",
    "MAX_MACRO",
    "MAX_MEAL_ITEMS",
    "MAX_NOTE_LENGTH",
    "NUTRIENT_KEYS",
    # validation
    "apply_nutrient_patch",
    "collect_nutrient_patch",
    "food_nutrients",
    "is_date_key",
    "normalize_food_name",
    "parse_nutrient_patch",
    "valid_meal_type",
    "valid_time",
    "valid_unit",
    "validate_amount",
    "validate_name",
    "validate_note",
    "validate_nutrient",
    # serialization/nutrition
    "add_nutrients",
    "assemble_meal_bundles",
    "food_item_ref",
    "food_item_sync_value",
    "food_item_value",
    "meal_item_calories",
    "meal_item_nutrient",
    "meal_item_nutrition",
    "meal_item_value",
    "meal_value",
    # catalog
    "list_food_items",
    "search_food_items",
    "create_food_item",
    "create_food_item_and_add_to_meal",
    "update_food_item",
    "delete_food_item",
    "food_item_uses",
    "resolve_food_item",
    "food_item_snapshot",
    "restore_food_item_snapshot",
    "undo_create_food_item",
    # meals
    "get_meal",
    "list_meals",
    "log_meal",
    "update_meal",
    "soft_delete_meal",
    "delete_meal",
    "meal_snapshot",
    "restore_meal_snapshot",
    "hard_delete_meal",
    "latest_meal",
    "add_meal_item",
    "update_meal_item",
    "delete_meal_item",
    "user_today",
    # sync / account cleanup
    "apply_sync_nutrition",
    "sync_nutrition",
    "get_sync_state",
    "nutrition_sync_state",
    "delete_user_nutrition_data",
    "cleanup_user_nutrition",
]
