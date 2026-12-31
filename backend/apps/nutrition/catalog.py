"""Personal food catalog services."""

from __future__ import annotations

from collections.abc import Mapping

from django.db import transaction

from apps.common.timeutil import now_ms

from .models import FoodItem, new_id
from .serialization import (
    food_item_ref,
    food_item_value,
    food_snapshot_from_food,
)
from .validation import (
    NUTRIENT_KEYS,
    UNSET,
    apply_nutrient_patch,
    as_int64,
    as_map,
    as_string,
    collect_nutrient_patch,
    food_nutrients,
    normalize_food_name,
    parse_nutrient_patch,
    tool_error,
    user_id_of,
    valid_unit,
    validate_amount,
    validate_name,
)


def _get_owned_food(user_id, item_id) -> FoodItem | None:
    return FoodItem.objects.filter(pk=item_id, owner_id=user_id).first()


def list_food_items(user_id) -> list[FoodItem]:
    """All catalog rows owned by the user, including tombstones."""
    uid = user_id_of(user_id)
    return list(FoodItem.objects.filter(owner_id=uid).order_by("-is_active", "name"))


def search_food_items(user_id, query="", limit=20) -> list[dict]:
    """Search active catalog rows and rank exact/prefix/substring/token matches."""
    uid = user_id_of(user_id)
    try:
        numeric_limit = int(limit)
    except (TypeError, ValueError):
        numeric_limit = 20
    if numeric_limit <= 0:
        numeric_limit = 20
    if numeric_limit > 50:
        numeric_limit = 50

    rows = list(
        FoodItem.objects.filter(owner_id=uid, is_active=True).order_by("name")
    )
    needle = normalize_food_name(query)
    matches: list[tuple[int, FoodItem]] = []
    for row in rows:
        score = 10
        if needle != "":
            if row.normalized_name == needle:
                score = 0
            elif row.normalized_name.startswith(needle):
                score = 1
            elif needle in row.normalized_name:
                score = 2
            else:
                tokens = needle.split()
                if not tokens or not all(token in row.normalized_name for token in tokens):
                    continue
                score = 3
        matches.append((score, row))

    matches.sort(key=lambda pair: (pair[0], pair[1].name.lower()))
    matches = matches[:numeric_limit]

    items: list[dict] = []
    for _, row in matches:
        value = {
            "id": row.id,
            "name": row.name,
            "default_unit": row.default_unit,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        for key in NUTRIENT_KEYS:
            value[key] = getattr(row, key)
        items.append(value)
    return items


def _validate_food_create_input(name, default_unit, nutrients, kwargs) -> tuple[str, str, str, dict]:
    clean_name, normalized = validate_name(name)
    unit = as_string(default_unit).strip()
    if unit == "":
        unit = "g"
    if not valid_unit(unit):
        raise tool_error("INVALID_INPUT", "default_unit: g | ml | pcs")
    patch = collect_nutrient_patch(nutrients, **kwargs)
    nutrient_values = apply_nutrient_patch({key: None for key in NUTRIENT_KEYS}, patch)
    return clean_name, normalized, unit, nutrient_values


def create_food_item(
    user_id,
    name,
    default_unit="g",
    nutrients=None,
    *,
    calories=UNSET,
    protein=UNSET,
    fat=UNSET,
    carbs=UNSET,
) -> dict:
    """Create a catalog item or reactivate its tombstone with the same normalized name."""
    uid = user_id_of(user_id)
    clean_name, normalized, unit, values = _validate_food_create_input(
        name,
        default_unit,
        nutrients,
        {"calories": calories, "protein": protein, "fat": fat, "carbs": carbs},
    )
    with transaction.atomic():
        existing = FoodItem.objects.filter(owner_id=uid, normalized_name=normalized).first()
        now = now_ms()
        if existing is not None:
            if existing.is_active:
                raise tool_error(
                    "FOOD_ITEM_EXISTS",
                    "A food item with this name already exists.",
                    hint="Use update_food_item to edit the existing item.",
                    candidates=[food_item_ref(existing)],
                )
            existing.name = clean_name
            existing.normalized_name = normalized
            existing.default_unit = unit
            for key in NUTRIENT_KEYS:
                setattr(existing, key, values[key])
            existing.is_active = True
            existing.updated_at = now
            existing.save(
                update_fields=[
                    "name",
                    "normalized_name",
                    "default_unit",
                    *NUTRIENT_KEYS,
                    "is_active",
                    "updated_at",
                ]
            )
            return food_item_value(existing)

        row = FoodItem(
            owner_id=uid,
            name=clean_name,
            normalized_name=normalized,
            default_unit=unit,
            is_active=True,
            created_at=now,
            updated_at=now,
            **values,
        )
        row.save(force_insert=True)
        return food_item_value(row)


def create_food_item_and_add_to_meal(
    user_id,
    meal_id,
    name,
    amount,
    default_unit="g",
    unit=None,
    nutrients=None,
    *,
    calories=UNSET,
    protein=UNSET,
    fat=UNSET,
    carbs=UNSET,
) -> dict:
    """Atomically create/reuse a catalog item and add (or update) it in a meal.

    The meal must be active and owned by the user. Existing active catalog rows
    with the same normalized name are reused; deleted rows are reactivated.
    """
    from .meals import get_meal
    from .models import Meal, MealItem
    from .serialization import meal_item_value

    uid = user_id_of(user_id)
    clean_name, normalized, food_unit, values = _validate_food_create_input(
        name,
        default_unit,
        nutrients,
        {"calories": calories, "protein": protein, "fat": fat, "carbs": carbs},
    )
    clean_amount = validate_amount(amount)

    with transaction.atomic():
        meal = Meal.objects.filter(pk=meal_id, owner_id=uid, deleted_at__isnull=True).first()
        if meal is None:
            raise tool_error("MEAL_NOT_FOUND", "Meal not found.")

        now = now_ms()
        food = FoodItem.objects.filter(owner_id=uid, normalized_name=normalized).first()
        if food is None:
            food = FoodItem.objects.create(
                owner_id=uid,
                name=clean_name,
                normalized_name=normalized,
                default_unit=food_unit,
                is_active=True,
                created_at=now,
                updated_at=now,
                **values,
            )
        elif not food.is_active:
            # Reuse the deleted row so historical meal items keep resolving it.
            food.name = clean_name
            food.normalized_name = normalized
            food.default_unit = food_unit
            for key in NUTRIENT_KEYS:
                setattr(food, key, values[key])
            food.is_active = True
            food.updated_at = now
            food.save(
                update_fields=[
                    "name",
                    "normalized_name",
                    "default_unit",
                    *NUTRIENT_KEYS,
                    "is_active",
                    "updated_at",
                ]
            )

        item_unit = as_string(unit).strip()
        if item_unit == "":
            item_unit = food.default_unit
        if not valid_unit(item_unit):
            raise tool_error("INVALID_INPUT", "unit: g | ml | pcs")

        existing_item = MealItem.objects.filter(
            meal_id=meal.id,
            food_id=food.id,
            deleted_at__isnull=True,
        ).first()
        if existing_item is not None:
            existing_item.amount = clean_amount
            existing_item.unit = item_unit
            if not isinstance(existing_item.snapshot, Mapping):
                existing_item.snapshot = food_snapshot_from_food(food)
            existing_item.updated_at = now
            existing_item.save(
                update_fields=["amount", "unit", "snapshot", "updated_at"]
            )
            created = False
            item = existing_item
        else:
            max_position = (
                MealItem.objects.filter(meal_id=meal.id, deleted_at__isnull=True)
                .order_by("-position")
                .values_list("position", flat=True)
                .first()
                or 0
            )
            item = MealItem.objects.create(
                id=new_id(),
                meal_id=meal.id,
                food_id=food.id,
                position=max_position + 1,
                amount=clean_amount,
                unit=item_unit,
                snapshot=food_snapshot_from_food(food),
                created_at=now,
                updated_at=now,
            )
            created = True

        meal.updated_at = now
        meal.save(update_fields=["updated_at"])
        return {
            "food_item": food_item_value(food),
            "item": meal_item_value(item, food),
            "meal": get_meal(uid, meal.id),
            "created": created,
        }


def update_food_item(user_id, item_id, patch: Mapping) -> dict:
    """Patch an active item. Omitted nutrients stay; explicit None clears."""
    uid = user_id_of(user_id)
    patch = as_map(patch)
    row = _get_owned_food(uid, item_id)
    if row is None or not row.is_active:
        raise tool_error("FOOD_ITEM_NOT_FOUND", "Food item not found.")

    name = row.name
    if "name" in patch and patch["name"] is not None:
        name, _ = validate_name(patch["name"])
    normalized = normalize_food_name(name)

    unit = row.default_unit
    raw_unit = None
    if "default_unit" in patch:
        raw_unit = patch["default_unit"]
    elif "defaultUnit" in patch:
        raw_unit = patch["defaultUnit"]
    if raw_unit is not None:
        unit = as_string(raw_unit).strip()
        if not valid_unit(unit):
            raise tool_error("INVALID_INPUT", "default_unit: g | ml | pcs")

    nutrient_patch = parse_nutrient_patch(patch)
    values = apply_nutrient_patch(food_nutrients(row), nutrient_patch)

    with transaction.atomic():
        existing = (
            FoodItem.objects.filter(owner_id=uid, normalized_name=normalized)
            .exclude(pk=row.pk)
            .first()
        )
        if existing is not None:
            raise tool_error(
                "FOOD_ITEM_EXISTS",
                "Another food item with this name already exists.",
                candidates=[food_item_ref(existing)],
            )
        now = now_ms()
        row.name = name
        row.normalized_name = normalized
        row.default_unit = unit
        for key in NUTRIENT_KEYS:
            setattr(row, key, values[key])
        row.updated_at = now
        row.save(
            update_fields=[
                "name",
                "normalized_name",
                "default_unit",
                *NUTRIENT_KEYS,
                "updated_at",
            ]
        )
        return food_item_value(row)


def delete_food_item(user_id, item_id) -> dict:
    """Tombstone a catalog item; historical meal items keep resolving it."""
    uid = user_id_of(user_id)
    row = _get_owned_food(uid, item_id)
    if row is None or not row.is_active:
        raise tool_error("FOOD_ITEM_NOT_FOUND", "Food item not found.")
    now = now_ms()
    row.is_active = False
    row.updated_at = now
    row.save(update_fields=["is_active", "updated_at"])
    return food_item_value(row)


def food_item_uses(user_id, item_id) -> int:
    uid = user_id_of(user_id)
    from .models import MealItem

    return MealItem.objects.filter(food_id=item_id, food__owner_id=uid).count()


def resolve_food_item(user_id, value) -> FoodItem:
    """Resolve a food item by id, exact normalized name, or unique token match."""
    uid = user_id_of(user_id)
    value = as_string(value).strip()
    if value == "":
        raise tool_error("INVALID_INPUT", "food_item is required.")

    row = _get_owned_food(uid, value)
    if row is not None:
        if not row.is_active:
            raise tool_error(
                "FOOD_ITEM_NOT_FOUND",
                "Food item not found.",
                hint="Create it with create_food_item or search_food_items first.",
            )
        return row

    normalized = normalize_food_name(value)
    row = FoodItem.objects.filter(owner_id=uid, normalized_name=normalized).first()
    if row is not None:
        if not row.is_active:
            raise tool_error(
                "FOOD_ITEM_NOT_FOUND",
                "Food item not found.",
                hint="Create it with create_food_item or search_food_items first.",
            )
        return row

    rows = list(FoodItem.objects.filter(owner_id=uid, is_active=True).order_by("-is_active", "name"))
    tokens = normalized.split()
    matches: list[FoodItem] = []
    for candidate in rows:
        if not tokens:
            continue
        if all(token in candidate.normalized_name for token in tokens):
            matches.append(candidate)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise tool_error(
            "AMBIGUOUS_FOOD_ITEM",
            "Several food items match this name.",
            hint="Use the exact id or a more specific name.",
            candidates=[food_item_ref(match) for match in matches[:10]],
        )
    raise tool_error(
        "FOOD_ITEM_NOT_FOUND",
        "Food item not found.",
        hint="Create it with create_food_item or search_food_items first.",
    )


def food_item_snapshot(user_id, item_id) -> dict | None:
    uid = user_id_of(user_id)
    row = _get_owned_food(uid, item_id)
    if row is None:
        return None
    item = {
        "id": row.id,
        "name": row.name,
        "defaultUnit": row.default_unit,
        "isActive": row.is_active,
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }
    for key in NUTRIENT_KEYS:
        item[key] = getattr(row, key)
    return {"kind": "food_item", "foodItem": item}


def restore_food_item_snapshot(user_id, snapshot: Mapping) -> None:
    uid = user_id_of(user_id)
    snapshot = as_map(snapshot)
    item = as_map(snapshot.get("foodItem"))
    item_id = as_string(item.get("id"))
    if item_id == "":
        return None
    row = _get_owned_food(uid, item_id)
    if row is None:
        return None

    raw_name = as_string(item.get("name"))
    if raw_name == "":
        name = row.name
        normalized = row.normalized_name
    else:
        name, normalized = validate_name(raw_name)
    unit = as_string(item.get("defaultUnit"))
    if not valid_unit(unit):
        unit = row.default_unit
    nutrient_patch = parse_nutrient_patch(item)
    values = apply_nutrient_patch(food_nutrients(row), nutrient_patch)
    is_active = item.get("isActive")
    if not isinstance(is_active, bool):
        is_active = row.is_active
    created_at = as_int64(item.get("createdAt")) or row.created_at
    updated_at = as_int64(item.get("updatedAt")) or now_ms()

    with transaction.atomic():
        existing = (
            FoodItem.objects.filter(owner_id=uid, normalized_name=normalized)
            .exclude(pk=row.pk)
            .first()
        )
        if existing is not None:
            raise tool_error(
                "FOOD_ITEM_EXISTS",
                "Another food item with this name already exists.",
                candidates=[food_item_ref(existing)],
            )
        row.name = name
        row.normalized_name = normalized
        row.default_unit = unit
        for key in NUTRIENT_KEYS:
            setattr(row, key, values[key])
        row.is_active = is_active
        row.created_at = created_at
        row.updated_at = updated_at
        row.save(
            update_fields=[
                "name",
                "normalized_name",
                "default_unit",
                *NUTRIENT_KEYS,
                "is_active",
                "created_at",
                "updated_at",
            ]
        )
    return None


def undo_create_food_item(user_id, item_id) -> None:
    """Undo creation: delete when unused, otherwise tombstone to keep history."""
    uid = user_id_of(user_id)
    uses = food_item_uses(uid, item_id)
    if uses > 0:
        FoodItem.objects.filter(pk=item_id, owner_id=uid).update(
            is_active=False,
            updated_at=now_ms(),
        )
        return None
    FoodItem.objects.filter(pk=item_id, owner_id=uid).delete()
    return None
