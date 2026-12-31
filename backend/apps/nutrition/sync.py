"""Sync application and full nutrition sync state."""

from __future__ import annotations

from collections.abc import Mapping

from django.db import transaction

from apps.common.timeutil import now_ms

from .models import FoodItem, Meal, MealItem
from .serialization import (
    assemble_meal_bundles,
    food_item_sync_value,
    food_snapshot_from_food,
)
from .validation import (
    MAX_MEAL_ITEMS,
    NUTRIENT_KEYS,
    apply_nutrient_patch,
    as_float,
    as_int,
    as_map,
    as_string,
    deterministic_id,
    food_nutrients,
    int_or_now,
    is_date_key,
    js_number_string,
    merge_notes,
    parse_nutrient_patch,
    tool_error,
    user_id_of,
    valid_meal_type,
    valid_time,
    valid_unit,
    validate_amount,
    validate_name,
    validate_note,
)


def _unique_strings(values) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if isinstance(value, str) and value != "" and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def _string_list(value) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            out.append(item)
        elif item is not None:
            out.append(as_string(item))
    return out


def _strict_string(value) -> str:
    return value if isinstance(value, str) else ""


def _validate_sync_shape(payload: Mapping) -> tuple[list, list]:
    food_items_raw = payload.get("foodItems")
    if food_items_raw is not None:
        if not isinstance(food_items_raw, (list, tuple)) or len(food_items_raw) > 5000:
            raise tool_error("INVALID_INPUT", "foodItems must be an array of at most 5000 items.")
        foods = list(food_items_raw)
    else:
        foods = []

    meals_raw = payload.get("meals")
    if meals_raw is not None:
        if not isinstance(meals_raw, (list, tuple)) or len(meals_raw) > 5000:
            raise tool_error("INVALID_INPUT", "meals must be an array of at most 5000 items.")
        meals = list(meals_raw)
        for raw in meals:
            if not isinstance(raw, Mapping):
                raise tool_error("INVALID_INPUT", "Invalid meal bundle.")
            items = raw.get("items")
            if not isinstance(items, (list, tuple)) or len(items) > MAX_MEAL_ITEMS:
                raise tool_error(
                    "INVALID_INPUT",
                    "meal items must be an array of at most 100 items.",
                )
            for item_raw in items:
                if not isinstance(item_raw, Mapping):
                    continue
                if "foodSnapshot" in item_raw:
                    snapshot_value = item_raw.get("foodSnapshot")
                    if snapshot_value is not None and not isinstance(
                        snapshot_value, Mapping
                    ):
                        raise tool_error(
                            "INVALID_INPUT",
                            "foodSnapshot must be an object or null.",
                        )
    else:
        meals = []

    for key in ("deletedMealIds", "deletedMealItemIds"):
        if key not in payload or payload[key] is None:
            continue
        value = payload[key]
        if not isinstance(value, (list, tuple)) or len(value) > 5000:
            raise tool_error("INVALID_INPUT", key + " must be an array of ids.")
        for item in value:
            if not isinstance(item, str) or len(item) < 1 or len(item) > 200:
                raise tool_error("INVALID_INPUT", key + " must be an array of ids.")
    return foods, meals


def apply_sync_nutrition(user_id, payload: Mapping) -> None:
    """Apply nutrition part of a sync payload atomically with ownership checks."""
    uid = user_id_of(user_id)
    payload = as_map(payload)
    raw_foods, raw_meals = _validate_sync_shape(payload)

    with transaction.atomic():
        now = now_ms()

        # 1. Food catalog. Merge by id/updatedAt and by normalized name.
        ids: list[str] = []
        for raw in raw_foods:
            item = as_map(raw)
            item_id = _strict_string(item.get("id"))
            if item_id != "":
                ids.append(item_id)
        existing_food_rows = list(FoodItem.objects.filter(pk__in=_unique_strings(ids)))
        existing_food_by_id: dict[str, FoodItem] = {}
        for row in existing_food_rows:
            if row.owner_id != uid:
                raise tool_error(
                    "FOOD_ITEM_ID_CONFLICT",
                    f"Food item {row.id} already belongs to another user.",
                    hint=(
                        "Importing another user's food item is not allowed. "
                        "Change the id or clear local data."
                    ),
                )
            existing_food_by_id[row.id] = row

        remap_food: dict[str, str] = {}
        canonical_by_norm: dict[str, FoodItem] = {}

        for raw in raw_foods:
            item = as_map(raw)
            item_id = _strict_string(item.get("id"))
            if item_id == "":
                continue
            name, normalized = validate_name(item.get("name"))
            unit = as_string(item.get("defaultUnit")).strip()
            if unit == "":
                unit = as_string(item.get("default_unit")).strip()
            if unit == "":
                unit = "g"
            if not valid_unit(unit):
                raise tool_error("INVALID_INPUT", "Invalid food item unit: " + unit)
            nutrient_patch = parse_nutrient_patch(item)
            is_active = True
            if isinstance(item.get("isActive"), bool):
                is_active = item["isActive"]
            created_at = int_or_now(item.get("createdAt"), now)
            updated_at = int_or_now(item.get("updatedAt"), now)

            existing = existing_food_by_id.get(item_id)
            canonical = canonical_by_norm.get(normalized)
            if canonical is None:
                found = FoodItem.objects.filter(
                    owner_id=uid,
                    normalized_name=normalized,
                ).first()
                if found is not None:
                    canonical = found
                    canonical_by_norm[normalized] = canonical
                    existing_food_by_id[found.id] = canonical

            if existing is not None:
                if canonical is not None and canonical.id != existing.id:
                    continue
                if updated_at > existing.updated_at:
                    values = apply_nutrient_patch(food_nutrients(existing), nutrient_patch)
                    existing.name = name
                    existing.normalized_name = normalized
                    existing.default_unit = unit
                    for key in NUTRIENT_KEYS:
                        setattr(existing, key, values[key])
                    existing.is_active = is_active
                    existing.updated_at = updated_at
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
                    canonical_by_norm[normalized] = existing
                continue

            if canonical is not None:
                # Another device already has this normalized name. Reuse the
                # canonical row and remap this device's references.
                remap_food[item_id] = canonical.id
                if updated_at > canonical.updated_at:
                    values = apply_nutrient_patch(food_nutrients(canonical), nutrient_patch)
                    canonical.name = name
                    canonical.normalized_name = normalized
                    canonical.default_unit = unit
                    for key in NUTRIENT_KEYS:
                        setattr(canonical, key, values[key])
                    canonical.is_active = is_active
                    canonical.updated_at = updated_at
                    canonical.save(
                        update_fields=[
                            "name",
                            "normalized_name",
                            "default_unit",
                            *NUTRIENT_KEYS,
                            "is_active",
                            "updated_at",
                        ]
                    )
                continue

            values = apply_nutrient_patch({key: None for key in NUTRIENT_KEYS}, nutrient_patch)
            row = FoodItem(
                id=item_id,
                owner_id=uid,
                name=name,
                normalized_name=normalized,
                default_unit=unit,
                is_active=is_active,
                created_at=created_at,
                updated_at=updated_at,
                **values,
            )
            row.save(force_insert=True)
            existing_food_by_id[item_id] = row
            canonical_by_norm[normalized] = row

        def food_id_for_meal(original: str) -> str:
            return remap_food.get(original, original)

        # Meal items may reference an existing server food not included in foodItems.
        referenced_food_ids: list[str] = []
        seen_referenced_food: set[str] = set()
        for raw in raw_meals:
            bundle = as_map(raw)
            for raw_item in bundle.get("items") or []:
                item_map = as_map(raw_item)
                food_id = food_id_for_meal(
                    as_string(item_map.get("foodItemId", item_map.get("food_item_id")))
                )
                if food_id == "" or food_id in seen_referenced_food:
                    continue
                if food_id in existing_food_by_id:
                    continue
                seen_referenced_food.add(food_id)
                referenced_food_ids.append(food_id)

        foreign_food_ids: set[str] = set()
        if referenced_food_ids:
            for row in FoodItem.objects.filter(pk__in=referenced_food_ids):
                if row.owner_id != uid:
                    foreign_food_ids.add(row.id)
                    continue
                existing_food_by_id[row.id] = row

        # 2. Tombstones with ownership checks before mutating anything.
        deleted_meal_ids = _unique_strings(_string_list(payload.get("deletedMealIds")))
        for row in Meal.objects.filter(pk__in=deleted_meal_ids):
            if row.owner_id != uid:
                raise tool_error(
                    "MEAL_ID_CONFLICT",
                    f"Meal {row.id} already belongs to another user.",
                    hint="Deleting another user's meal is not allowed.",
                )

        deleted_item_ids = _unique_strings(_string_list(payload.get("deletedMealItemIds")))
        for row in MealItem.objects.select_related("meal").filter(pk__in=deleted_item_ids):
            if row.meal.owner_id != uid:
                raise tool_error(
                    "MEAL_ITEM_ID_CONFLICT",
                    f"Meal item {row.id} belongs to another user's meal.",
                    hint="Deleting another user's meal items is not allowed.",
                )

        for meal_id in deleted_meal_ids:
            Meal.objects.filter(
                pk=meal_id,
                owner_id=uid,
                deleted_at__isnull=True,
            ).update(deleted_at=now, updated_at=now)

        deleted_item_set: set[str] = set()
        for item_id in deleted_item_ids:
            deleted_item_set.add(item_id)
            MealItem.objects.filter(
                pk=item_id,
                meal__owner_id=uid,
                deleted_at__isnull=True,
            ).update(deleted_at=now, updated_at=now)

        # 3. Incoming meals: ownership first, then timestamp-based merge.
        meal_ids: list[str] = []
        seen_meals: set[str] = set()
        for raw in raw_meals:
            meal_map = as_map(as_map(raw).get("meal"))
            meal_id = _strict_string(meal_map.get("id"))
            if meal_id == "":
                raise tool_error("INVALID_INPUT", "A meal has no id.")
            if meal_id in seen_meals:
                raise tool_error("INVALID_INPUT", f"Meal {meal_id} appears twice in the request.")
            seen_meals.add(meal_id)
            meal_ids.append(meal_id)

        existing_meal_by_id: dict[str, Meal] = {}
        for row in Meal.objects.filter(pk__in=meal_ids):
            if row.owner_id != uid:
                raise tool_error(
                    "MEAL_ID_CONFLICT",
                    f"Meal {row.id} already belongs to another user.",
                    hint=(
                        "Importing another user's meal is not allowed. "
                        "Change the id or clear local data."
                    ),
                )
            existing_meal_by_id[row.id] = row

        incoming_item_ids: list[str] = []
        seen_items: set[str] = set()
        for raw in raw_meals:
            bundle = as_map(raw)
            for raw_item in bundle.get("items") or []:
                item_map = as_map(raw_item)
                item_id = _strict_string(item_map.get("id"))
                if item_id == "":
                    raise tool_error("INVALID_INPUT", "A meal item has no id.")
                if item_id in seen_items:
                    raise tool_error("INVALID_INPUT", f"Meal item {item_id} appears twice.")
                seen_items.add(item_id)
                incoming_item_ids.append(item_id)

        item_by_id: dict[str, MealItem] = {}
        for row in MealItem.objects.select_related("meal").filter(pk__in=incoming_item_ids):
            if row.meal.owner_id != uid:
                raise tool_error(
                    "MEAL_ITEM_ID_CONFLICT",
                    f"Meal item {row.id} belongs to another user's meal.",
                    hint="Importing another user's meal item is not allowed.",
                )
            item_by_id[row.id] = row

        deleted_meal_set = set(deleted_meal_ids)

        for raw in raw_meals:
            bundle = as_map(raw)
            incoming = as_map(bundle.get("meal"))
            meal_id = as_string(incoming.get("id"))
            if meal_id in deleted_meal_set:
                continue
            existing = existing_meal_by_id.get(meal_id)
            if existing is not None and existing.deleted_at is not None:
                continue

            date_value = as_string(incoming.get("date"))
            if not is_date_key(date_value):
                raise tool_error(
                    "INVALID_INPUT",
                    f"Invalid meal date {meal_id}: YYYY-MM-DD",
                )
            meal_type = as_string(incoming.get("mealType"))
            if meal_type == "":
                meal_type = as_string(incoming.get("meal_type"))
            if not valid_meal_type(meal_type):
                raise tool_error("INVALID_INPUT", f"Invalid meal type {meal_type}.")
            time_value = as_string(incoming.get("time"))
            if time_value != "" and not valid_time(time_value):
                raise tool_error(
                    "INVALID_INPUT",
                    f"Invalid meal time {meal_id}: HH:mm",
                )
            note = validate_note(as_string(incoming.get("note")))

            if existing is None:
                row = Meal.objects.create(
                    id=meal_id,
                    owner_id=uid,
                    date=date_value,
                    time=time_value or None,
                    meal_type=meal_type,
                    note=note or None,
                    created_at=int_or_now(incoming.get("createdAt"), now),
                    updated_at=int_or_now(incoming.get("updatedAt"), now),
                    source="web",
                )
                existing_meal_by_id[meal_id] = row
            else:
                incoming_updated = existing.updated_at + 1
                if "updatedAt" in incoming and incoming["updatedAt"] is not None:
                    parsed_updated = as_float(incoming["updatedAt"])
                    if parsed_updated is not None:
                        incoming_updated = int(parsed_updated)
                if incoming_updated > existing.updated_at:
                    time_ptr = time_value or None
                    note_ptr = note or None
                    existing.date = date_value
                    existing.time = time_ptr
                    existing.meal_type = meal_type
                    existing.note = merge_notes(existing.note, note_ptr)
                    existing.updated_at = int_or_now(incoming.get("updatedAt"), now)
                    existing.save(
                        update_fields=["date", "time", "meal_type", "note", "updated_at"]
                    )

            all_items = list(
                MealItem.objects.filter(meal_id=meal_id).order_by("position", "created_at")
            )
            next_position = 0
            for item in all_items:
                if item.position > next_position:
                    next_position = item.position
                item_by_id[item.id] = item

            seen_food: set[str] = set()
            for raw_item in bundle.get("items") or []:
                value = as_map(raw_item)
                item_id = as_string(value.get("id"))
                if item_id in deleted_item_set:
                    continue
                existing_item = item_by_id.get(item_id)
                if existing_item is not None and existing_item.deleted_at is not None:
                    continue
                food_id = food_id_for_meal(
                    as_string(value.get("foodItemId", value.get("food_item_id")))
                )
                if food_id not in existing_food_by_id:
                    if food_id in foreign_food_ids:
                        raise tool_error(
                            "FOOD_ITEM_ID_CONFLICT",
                            f"Food item {food_id} already belongs to another user.",
                            hint=(
                                "Referencing another user's food item is not allowed. "
                                "Change the id or clear local data."
                            ),
                        )
                    raise tool_error(
                        "INVALID_INPUT",
                        f"Unknown food item {food_id}. Pass it in foodItems.",
                    )
                if food_id in seen_food:
                    raise tool_error(
                        "INVALID_INPUT",
                        f"Food item {food_id} appears twice in meal {meal_id}.",
                    )
                seen_food.add(food_id)
                amount = validate_amount(value.get("amount"))
                unit = as_string(value.get("unit"))
                if not valid_unit(unit):
                    raise tool_error("INVALID_INPUT", "Invalid meal item unit: " + unit)
                position = next_position + 1
                parsed_position = as_int(value.get("position"))
                if parsed_position is not None and parsed_position > 0:
                    position = parsed_position
                created_at = int_or_now(value.get("createdAt"), now)
                updated_at = int_or_now(value.get("updatedAt"), now)
                incoming_snapshot = value.get("foodSnapshot")
                provided_snapshot = (
                    dict(incoming_snapshot)
                    if isinstance(incoming_snapshot, Mapping)
                    else None
                )
                current_food = existing_food_by_id.get(food_id)
                derived_snapshot = (
                    food_snapshot_from_food(current_food)
                    if current_food is not None
                    else None
                )

                existing_item = item_by_id.get(item_id)
                if existing_item is not None:
                    if existing_item.meal_id == meal_id:
                        same_fields = (
                            existing_item.food_id == food_id
                            and existing_item.position == position
                            and float(existing_item.amount) == amount
                            and existing_item.unit == unit
                        )
                        if same_fields:
                            target_snapshot = None
                            if provided_snapshot is not None:
                                if (
                                    existing_item.snapshot != provided_snapshot
                                    and updated_at >= existing_item.updated_at
                                ):
                                    target_snapshot = provided_snapshot
                            elif not isinstance(existing_item.snapshot, Mapping):
                                target_snapshot = derived_snapshot
                            if (
                                target_snapshot is not None
                                and target_snapshot != existing_item.snapshot
                            ):
                                MealItem.objects.filter(pk=existing_item.id).update(
                                    snapshot=target_snapshot
                                )
                                existing_item.snapshot = target_snapshot
                            continue
                        if updated_at >= existing_item.updated_at:
                            conflict = (
                                MealItem.objects.filter(
                                    meal_id=meal_id,
                                    food_id=food_id,
                                    deleted_at__isnull=True,
                                )
                                .exclude(pk=existing_item.id)
                                .exists()
                            )
                            if conflict:
                                raise tool_error(
                                    "INVALID_INPUT",
                                    f"Food item {food_id} appears twice in meal {meal_id}.",
                                )
                            if provided_snapshot is not None:
                                target_snapshot = provided_snapshot
                            elif isinstance(existing_item.snapshot, Mapping):
                                target_snapshot = existing_item.snapshot
                            else:
                                target_snapshot = derived_snapshot
                            existing_item.food_id = food_id
                            existing_item.position = position
                            existing_item.amount = amount
                            existing_item.unit = unit
                            existing_item.snapshot = target_snapshot
                            existing_item.updated_at = updated_at
                            existing_item.deleted_at = None
                            existing_item.save(
                                update_fields=[
                                    "food_id",
                                    "position",
                                    "amount",
                                    "unit",
                                    "snapshot",
                                    "updated_at",
                                    "deleted_at",
                                ]
                            )
                        continue
                    item_id = deterministic_id(
                        "meal_item",
                        uid,
                        meal_id,
                        item_id,
                        food_id,
                        js_number_string(amount),
                        unit,
                    )
                    if item_id in item_by_id:
                        continue

                next_position += 1
                if MealItem.objects.filter(pk=item_id).exists():
                    continue
                active_conflict = any(
                    item.meal_id == meal_id
                    and item.food_id == food_id
                    and item.deleted_at is None
                    for item in item_by_id.values()
                )
                if active_conflict:
                    raise tool_error(
                        "INVALID_INPUT",
                        f"Food item {food_id} appears twice in meal {meal_id}.",
                    )
                snapshot = (
                    provided_snapshot
                    if provided_snapshot is not None
                    else derived_snapshot
                )
                row = MealItem.objects.create(
                    id=item_id,
                    meal_id=meal_id,
                    food_id=food_id,
                    position=position,
                    amount=amount,
                    unit=unit,
                    snapshot=snapshot,
                    created_at=created_at,
                    updated_at=updated_at,
                )
                item_by_id[item_id] = row
    return None


def sync_nutrition(user_id, payload: Mapping) -> dict:
    """Apply a nutrition sync payload and return the full nutrition sync state."""
    apply_sync_nutrition(user_id, payload)
    return get_sync_state(user_id)


def get_sync_state(user_id, *, include_deleted: bool = True) -> dict:
    """Full nutrition sync-state with food catalog and meal bundles."""
    uid = user_id_of(user_id)
    food_rows = list(FoodItem.objects.filter(owner_id=uid).order_by("-is_active", "name"))
    food_items = [food_item_sync_value(row) for row in food_rows]
    meal_queryset = Meal.objects.filter(owner_id=uid)
    if not include_deleted:
        meal_queryset = meal_queryset.filter(deleted_at__isnull=True)
    meal_rows = list(meal_queryset.order_by("date", "created_at"))
    meals = assemble_meal_bundles(uid, meal_rows, include_deleted=include_deleted)
    return {"foodItems": food_items, "meals": meals, "syncedAt": now_ms()}


nutrition_sync_state = get_sync_state
