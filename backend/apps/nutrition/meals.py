"""Meal and meal-item services."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, Max

from apps.common.timeutil import now_ms

from .catalog import resolve_food_item
from .models import FoodItem, Meal, MealItem, new_id
from .serialization import (
    assemble_meal_bundles,
    food_snapshot_from_food,
    meal_item_value,
    meal_value,
)
from .validation import (
    MAX_MEAL_ITEMS,
    NUTRIENT_KEYS,
    as_float,
    as_int,
    as_int64,
    as_map,
    as_string,
    is_date_key,
    tool_error,
    truthy,
    user_id_of,
    valid_meal_type,
    valid_time,
    valid_unit,
    validate_amount,
    validate_note,
)


def user_today(user_id, *, now: dt.datetime | None = None) -> str:
    """Return today's YYYY-MM-DD in the user's profile timezone.

    Nutrition does not own the profile model yet; when a training profile with
    a timezone field is present it is used, otherwise Europe/Moscow is the
    same default as the Go backend.
    """
    uid = user_id_of(user_id)
    tz_name = "Europe/Moscow"
    try:
        from django.apps import apps as django_apps

        try:
            profile_model = django_apps.get_model("training", "UserProfile")
        except LookupError:
            profile_model = None
        if profile_model is not None:
            field_names = {field.name for field in profile_model._meta.get_fields()}
            if "timezone" in field_names:
                value = (
                    profile_model.objects.filter(user_id=uid)
                    .values_list("timezone", flat=True)
                    .first()
                )
                if value:
                    tz_name = value
    except Exception:
        pass

    try:
        zone = ZoneInfo(tz_name)
    except Exception:
        try:
            zone = ZoneInfo("Europe/Moscow")
        except Exception:
            zone = dt.timezone.utc
    instant = now or dt.datetime.now(dt.timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=dt.timezone.utc)
    return instant.astimezone(zone).strftime("%Y-%m-%d")


def _active_meal(user_id, meal_id, *, hint: str = "") -> Meal | None:
    return Meal.objects.filter(
        pk=meal_id,
        owner_id=user_id,
        deleted_at__isnull=True,
    ).first()


def get_meal(user_id, meal_id) -> dict:
    uid = user_id_of(user_id)
    row = _active_meal(uid, meal_id)
    if row is None:
        raise tool_error(
            "MEAL_NOT_FOUND",
            "Meal not found.",
            hint="Check the meal id; list_meals returns available meals.",
        )
    return assemble_meal_bundles(uid, [row], include_deleted=False)[0]


def list_meals(
    user_id,
    filters: Mapping | None = None,
    *,
    from_date=None,
    to_date=None,
    limit=20,
) -> dict:
    """List active meals for a date range with compact item previews."""
    uid = user_id_of(user_id)
    raw_limit = limit
    raw_from = from_date
    raw_to = to_date
    if isinstance(filters, Mapping):
        if "limit" in filters and truthy(filters["limit"]):
            parsed = as_int(filters["limit"])
            if parsed is not None:
                raw_limit = parsed
        if "from" in filters and as_string(filters["from"]).strip() != "":
            raw_from = filters["from"]
        elif "from_date" in filters and as_string(filters["from_date"]).strip() != "":
            raw_from = filters["from_date"]
        if "to" in filters and as_string(filters["to"]).strip() != "":
            raw_to = filters["to"]
        elif "to_date" in filters and as_string(filters["to_date"]).strip() != "":
            raw_to = filters["to_date"]

    try:
        numeric_limit = int(raw_limit) if raw_limit is not None else 20
    except (TypeError, ValueError):
        numeric_limit = 20
    if numeric_limit < 1:
        numeric_limit = 1
    if numeric_limit > 100:
        numeric_limit = 100

    date_from = as_string(raw_from).strip()
    if date_from != "" and not is_date_key(date_from):
        raise tool_error("INVALID_INPUT", "from: YYYY-MM-DD")
    date_to = as_string(raw_to).strip()
    if date_to != "" and not is_date_key(date_to):
        raise tool_error("INVALID_INPUT", "to: YYYY-MM-DD")

    query = Meal.objects.filter(owner_id=uid, deleted_at__isnull=True)
    if date_from:
        query = query.filter(date__gte=date_from)
    if date_to:
        query = query.filter(date__lte=date_to)
    rows = list(
        query.order_by("-date", F("time").desc(nulls_last=True), "-created_at")[
            : numeric_limit + 1
        ]
    )
    has_more = len(rows) > numeric_limit
    if has_more:
        rows = rows[:numeric_limit]

    bundles = assemble_meal_bundles(uid, rows, include_deleted=False)
    items: list[dict] = []
    for bundle in bundles:
        meal = bundle["meal"]
        preview = []
        for item in bundle["items"]:
            food = item.get("foodItem") or {}
            preview_item = {
                "id": item["id"],
                "food_item_id": item["foodItemId"],
                "name": food.get("name"),
                "amount": item["amount"],
                "unit": item["unit"],
            }
            for key in NUTRIENT_KEYS:
                preview_item[key] = item[key]
            preview.append(preview_item)
        out = {
            "id": meal["id"],
            "date": meal["date"],
            "time": meal["time"],
            "meal_type": meal["mealType"],
            "note": meal["note"],
            "item_count": len(preview),
            "items": preview,
        }
        for key in NUTRIENT_KEYS:
            out[key] = bundle[key]
            out[key + "_complete"] = bundle[key + "_complete"]
        items.append(out)
    return {"ok": True, "items": items, "has_more": has_more}


def _parse_new_items(user_id, raw) -> list[dict]:
    if not isinstance(raw, (list, tuple)) or len(raw) == 0:
        raise tool_error("INVALID_INPUT", "items must contain at least one item.")
    if len(raw) > MAX_MEAL_ITEMS:
        raise tool_error("INVALID_INPUT", "A meal can contain at most 100 items.")
    parsed: list[dict] = []
    seen_food: set[str] = set()
    seen_id: set[str] = set()
    for value in raw:
        item = as_map(value)
        item_id = ""
        if isinstance(item.get("id"), str) and item["id"].strip() != "":
            item_id = item["id"].strip()
        if item_id:
            if item_id in seen_id:
                raise tool_error("INVALID_INPUT", "Meal item id appears twice: " + item_id)
            seen_id.add(item_id)
        food_ref = as_string(item.get("food_item"))
        if food_ref == "":
            food_ref = as_string(item.get("food_item_id"))
        food = resolve_food_item(user_id, food_ref)
        if food.id in seen_food:
            raise tool_error(
                "INVALID_INPUT",
                "Food item appears twice in the meal; update its amount instead.",
            )
        seen_food.add(food.id)
        amount = validate_amount(item.get("amount"))
        unit = as_string(item.get("unit")).strip()
        if unit == "":
            unit = food.default_unit
        if not valid_unit(unit):
            raise tool_error("INVALID_INPUT", "unit: g | ml | pcs")
        parsed.append({"food": food, "amount": amount, "unit": unit})
    return parsed


def log_meal(
    user_id,
    input: Mapping | None = None,
    *,
    date=None,
    time=None,
    meal_type=None,
    note="",
    items=None,
    source="mcp",
) -> dict:
    """Create a meal with one or more resolved catalog items."""
    uid = user_id_of(user_id)
    data = as_map(input)
    raw_date = data.get("date", date)
    date_value = as_string(raw_date).strip()
    if date_value == "":
        date_value = user_today(uid)
    if not is_date_key(date_value):
        raise tool_error("INVALID_INPUT", "date: YYYY-MM-DD")

    raw_meal_type = data.get("meal_type", data.get("mealType", meal_type))
    meal_type_value = as_string(raw_meal_type).strip()
    if not valid_meal_type(meal_type_value):
        raise tool_error("INVALID_INPUT", "meal_type: breakfast | lunch | dinner | snack")

    raw_time = data.get("time", time)
    time_value = as_string(raw_time).strip()
    if time_value != "" and not valid_time(time_value):
        raise tool_error("INVALID_INPUT", "time: HH:mm")

    raw_note = data.get("note", note)
    note_value = validate_note(as_string(raw_note))

    raw_items = data.get("items", items)
    parsed = _parse_new_items(uid, raw_items)

    now = now_ms()
    meal_id = new_id()
    with transaction.atomic():
        Meal.objects.create(
            id=meal_id,
            owner_id=uid,
            date=date_value,
            time=time_value or None,
            meal_type=meal_type_value,
            note=note_value or None,
            created_at=now,
            updated_at=now,
            source=source or "mcp",
        )
        for index, item in enumerate(parsed, start=1):
            MealItem.objects.create(
                id=new_id(),
                meal_id=meal_id,
                food_id=item["food"].id,
                position=index,
                amount=item["amount"],
                unit=item["unit"],
                snapshot=food_snapshot_from_food(item["food"]),
                created_at=now,
                updated_at=now,
            )
    return get_meal(uid, meal_id)


def _replace_meal_items(meal_id: str, parsed: list[dict], now: int) -> None:
    existing = list(
        MealItem.objects.filter(meal_id=meal_id, deleted_at__isnull=True).order_by(
            "position", "created_at"
        )
    )
    by_id = {item.id: item for item in existing}
    active_food = {item.food_id: item.id for item in existing}

    final_food: dict[str, str | None] = {}
    for item in parsed:
        food_id = item["food"].id
        if food_id in final_food:
            raise tool_error("INVALID_INPUT", "Food item appears twice in the meal.")
        final_food[food_id] = active_food.get(food_id)

    keep = {item_id for item_id in final_food.values() if item_id}
    for item in existing:
        if item.id in keep:
            continue
        item.deleted_at = now
        item.updated_at = now
        item.save(update_fields=["deleted_at", "updated_at"])

    position_by_food = {item["food"].id: index for index, item in enumerate(parsed, start=1)}
    for item in parsed:
        item_id = final_food[item["food"].id]
        if item_id is None:
            continue
        row = by_id[item_id]
        row.position = position_by_food[item["food"].id]
        row.amount = item["amount"]
        row.unit = item["unit"]
        if not isinstance(row.snapshot, Mapping):
            row.snapshot = food_snapshot_from_food(item["food"])
        row.updated_at = now
        row.deleted_at = None
        row.save(
            update_fields=[
                "position",
                "amount",
                "unit",
                "snapshot",
                "updated_at",
                "deleted_at",
            ]
        )

    for item in parsed:
        if final_food[item["food"].id] is not None:
            continue
        MealItem.objects.create(
            id=new_id(),
            meal_id=meal_id,
            food_id=item["food"].id,
            position=position_by_food[item["food"].id],
            amount=item["amount"],
            unit=item["unit"],
            snapshot=food_snapshot_from_food(item["food"]),
            created_at=now,
            updated_at=now,
        )


def update_meal(user_id, meal_id, patch: Mapping) -> dict:
    """Update fields and/or replace the complete item list preserving item ids."""
    uid = user_id_of(user_id)
    patch = as_map(patch)
    row = _active_meal(uid, meal_id)
    if row is None:
        raise tool_error("MEAL_NOT_FOUND", "Meal not found.")

    date_value = row.date
    if "date" in patch and patch["date"] is not None:
        date_value = as_string(patch["date"]).strip()
        if not is_date_key(date_value):
            raise tool_error("INVALID_INPUT", "date: YYYY-MM-DD")

    time_value = row.time
    if "time" in patch and patch["time"] is not None:
        candidate = as_string(patch["time"]).strip()
        if candidate == "":
            time_value = None
        elif not valid_time(candidate):
            raise tool_error("INVALID_INPUT", "time: HH:mm")
        else:
            time_value = candidate

    meal_type_value = row.meal_type
    raw_meal_type = None
    has_meal_type = False
    if "meal_type" in patch:
        raw_meal_type = patch["meal_type"]
        has_meal_type = True
    elif "mealType" in patch:
        raw_meal_type = patch["mealType"]
        has_meal_type = True
    if has_meal_type and raw_meal_type is not None:
        meal_type_value = as_string(raw_meal_type).strip()
        if not valid_meal_type(meal_type_value):
            raise tool_error("INVALID_INPUT", "meal_type: breakfast | lunch | dinner | snack")

    note_value = row.note
    if "note" in patch and patch["note"] is not None:
        cleaned_note = validate_note(as_string(patch["note"]))
        note_value = cleaned_note or None

    raw_items = patch.get("items")
    items_present = "items" in patch and raw_items is not None
    parsed = _parse_new_items(uid, raw_items) if items_present else None

    now = now_ms()
    with transaction.atomic():
        if items_present:
            _replace_meal_items(row.id, parsed, now)
        row.date = date_value
        row.time = time_value
        row.meal_type = meal_type_value
        row.note = note_value
        row.updated_at = now
        row.save(update_fields=["date", "time", "meal_type", "note", "updated_at"])
    return get_meal(uid, row.id)


def soft_delete_meal(user_id, meal_id) -> dict:
    uid = user_id_of(user_id)
    row = _active_meal(uid, meal_id)
    if row is None:
        raise tool_error("MEAL_NOT_FOUND", "Meal not found.")
    now = now_ms()
    row.deleted_at = now
    row.updated_at = now
    row.save(update_fields=["deleted_at", "updated_at"])
    return {"meal_id": row.id, "deleted_at": now, "meal": meal_value(row)}


delete_meal = soft_delete_meal


def meal_snapshot(user_id, meal_id) -> dict | None:
    uid = user_id_of(user_id)
    row = Meal.objects.filter(pk=meal_id, owner_id=uid).first()
    if row is None:
        return None
    items = (
        MealItem.objects.select_related("food")
        .filter(meal_id=row.id)
        .order_by("position", "created_at")
    )
    out_items = []
    for item in items:
        snapshot = (
            dict(item.snapshot)
            if isinstance(item.snapshot, Mapping)
            else (
                food_snapshot_from_food(item.food)
                if item.food is not None
                else None
            )
        )
        out_items.append(
            {
                "id": item.id,
                "mealId": item.meal_id,
                "foodItemId": item.food_id,
                "foodSnapshot": snapshot,
                "position": item.position,
                "amount": item.amount,
                "unit": item.unit,
                "createdAt": item.created_at,
                "updatedAt": item.updated_at,
                "deletedAt": item.deleted_at,
            }
        )
    return {"kind": "meal", "meal": meal_value(row), "items": out_items}


def _snapshot_string_ptr(values: Mapping, key: str) -> str | None:
    value = values.get(key)
    if isinstance(value, str) and value != "":
        return value
    return None


def _snapshot_int64_ptr(values: Mapping, key: str) -> int | None:
    if key not in values or values[key] is None:
        return None
    value = as_int64(values[key])
    return value


def restore_meal_snapshot(user_id, snapshot: Mapping) -> None:
    """Restore a meal and its items exactly from a before/after snapshot."""
    uid = user_id_of(user_id)
    snapshot = as_map(snapshot)
    meal = as_map(snapshot.get("meal"))
    meal_id = as_string(meal.get("id"))
    if meal_id == "":
        return None
    row = Meal.objects.filter(pk=meal_id, owner_id=uid).first()
    if row is None:
        raise tool_error("MEAL_NOT_FOUND", "Cannot undo: meal not found.")

    raw_items = snapshot.get("items")
    if not isinstance(raw_items, (list, tuple)):
        raw_items = []
    food_ids = set()
    for raw in raw_items:
        item = as_map(raw)
        food_id = as_string(item.get("foodItemId", item.get("food_item_id")))
        if food_id != "":
            food_ids.add(food_id)
    if (
        food_ids
        and FoodItem.objects.filter(pk__in=food_ids)
        .exclude(owner_id=uid)
        .exists()
    ):
        raise tool_error(
            "FOOD_ITEM_ID_CONFLICT",
            "Referencing another user's food item is not allowed.",
        )

    with transaction.atomic():
        MealItem.objects.filter(meal_id=meal_id).delete()
        created_at = as_int64(meal.get("createdAt"))
        updated_at = as_int64(meal.get("updatedAt"))
        row.date = as_string(meal.get("date"))
        row.time = _snapshot_string_ptr(meal, "time")
        row.meal_type = as_string(meal.get("mealType", meal.get("meal_type")))
        row.note = _snapshot_string_ptr(meal, "note")
        row.created_at = created_at if created_at is not None else row.created_at
        row.updated_at = updated_at if updated_at is not None else row.updated_at
        row.deleted_at = _snapshot_int64_ptr(meal, "deletedAt")
        source = as_string(meal.get("source"))
        row.source = source or row.source or "web"
        row.save(
            update_fields=[
                "date",
                "time",
                "meal_type",
                "note",
                "created_at",
                "updated_at",
                "deleted_at",
                "source",
            ]
        )

        for raw in raw_items:
            item = as_map(raw)
            food_id = as_string(item.get("foodItemId", item.get("food_item_id")))
            raw_snapshot = item.get("foodSnapshot")
            snapshot = (
                dict(raw_snapshot) if isinstance(raw_snapshot, Mapping) else None
            )
            MealItem.objects.create(
                id=as_string(item.get("id")),
                meal_id=meal_id,
                food_id=food_id,
                position=as_int(item.get("position")) or 0,
                amount=as_float(item.get("amount")) or 0.0,
                unit=as_string(item.get("unit")),
                snapshot=snapshot,
                created_at=as_int64(item.get("createdAt")) or 0,
                updated_at=as_int64(item.get("updatedAt")) or 0,
                deleted_at=_snapshot_int64_ptr(item, "deletedAt"),
            )
    return None


def hard_delete_meal(user_id, meal_id) -> None:
    uid = user_id_of(user_id)
    row = Meal.objects.filter(pk=meal_id, owner_id=uid).first()
    if row is None:
        return None
    with transaction.atomic():
        MealItem.objects.filter(meal_id=row.id).delete()
        Meal.objects.filter(pk=row.id, owner_id=uid).delete()
    return None


def latest_meal(user_id) -> dict | None:
    uid = user_id_of(user_id)
    row = (
        Meal.objects.filter(owner_id=uid, deleted_at__isnull=True)
        .order_by("-date", F("time").desc(nulls_last=True), "-created_at")
        .first()
    )
    if row is None:
        return None
    return assemble_meal_bundles(uid, [row], include_deleted=False)[0]


def _active_meal_item(user_id, item_id) -> MealItem | None:
    return (
        MealItem.objects.select_related("meal", "food")
        .filter(
            pk=item_id,
            meal__owner_id=user_id,
            meal__deleted_at__isnull=True,
            deleted_at__isnull=True,
        )
        .first()
    )


def add_meal_item(user_id, meal_id, food_item, amount, unit=None) -> dict:
    """Add a catalog item to an active meal or update its amount/unit if present."""
    uid = user_id_of(user_id)
    meal = _active_meal(uid, meal_id)
    if meal is None:
        raise tool_error("MEAL_NOT_FOUND", "Meal not found.")
    food = resolve_food_item(uid, food_item)
    clean_amount = validate_amount(amount)
    item_unit = as_string(unit).strip()
    if item_unit == "":
        item_unit = food.default_unit
    if not valid_unit(item_unit):
        raise tool_error("INVALID_INPUT", "unit: g | ml | pcs")

    now = now_ms()
    with transaction.atomic():
        item = MealItem.objects.filter(
            meal_id=meal.id,
            food_id=food.id,
            deleted_at__isnull=True,
        ).first()
        if item is not None:
            item.amount = clean_amount
            item.unit = item_unit
            if not isinstance(item.snapshot, Mapping):
                item.snapshot = food_snapshot_from_food(food)
            item.updated_at = now
            item.save(update_fields=["amount", "unit", "snapshot", "updated_at"])
        else:
            max_position = (
                MealItem.objects.filter(meal_id=meal.id, deleted_at__isnull=True)
                .aggregate(max_position=Max("position"))
                .get("max_position")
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
        meal.updated_at = now
        meal.save(update_fields=["updated_at"])
    return meal_item_value(item, food)


def update_meal_item(user_id, item_id, amount=None, unit=None) -> dict:
    uid = user_id_of(user_id)
    item = _active_meal_item(uid, item_id)
    if item is None:
        raise tool_error("MEAL_ITEM_NOT_FOUND", "Meal item not found.")

    if amount is not None:
        clean_amount = validate_amount(amount)
    else:
        clean_amount = item.amount

    if unit is not None:
        item_unit = as_string(unit).strip()
        if not valid_unit(item_unit):
            raise tool_error("INVALID_INPUT", "unit: g | ml | pcs")
    else:
        item_unit = item.unit

    now = now_ms()
    with transaction.atomic():
        item.amount = clean_amount
        item.unit = item_unit
        if not isinstance(item.snapshot, Mapping) and item.food is not None:
            item.snapshot = food_snapshot_from_food(item.food)
        item.updated_at = now
        item.save(update_fields=["amount", "unit", "snapshot", "updated_at"])
        Meal.objects.filter(pk=item.meal_id, owner_id=uid).update(updated_at=now)
    return meal_item_value(item, item.food)


def delete_meal_item(user_id, item_id) -> dict:
    uid = user_id_of(user_id)
    item = _active_meal_item(uid, item_id)
    if item is None:
        raise tool_error("MEAL_ITEM_NOT_FOUND", "Meal item not found.")
    now = now_ms()
    with transaction.atomic():
        item.deleted_at = now
        item.updated_at = now
        item.save(update_fields=["deleted_at", "updated_at"])
        Meal.objects.filter(pk=item.meal_id, owner_id=uid).update(updated_at=now)
    return {"meal_item_id": item.id, "deleted_at": now}
