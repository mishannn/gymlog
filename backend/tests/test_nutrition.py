import math
import time
import uuid

import pytest

from apps.accounts.models import User
from apps.common.errors import ToolError
from apps.nutrition import services as n
from apps.nutrition.models import FoodItem, Meal, MealItem

pytestmark = pytest.mark.django_db


def make_user(email: str, name: str = "Tester") -> User:
    return User.objects.create_user(email=email, password="password12345", name=name)


def expect_error(fn, code: str, message_contains: str | None = None) -> ToolError:
    with pytest.raises(ToolError) as exc_info:
        fn()
    error = exc_info.value
    assert error.code == code
    if message_contains is not None:
        assert message_contains in error.message
    return error


def test_food_validation_nutrients_null_vs_omitted_and_defaults():
    user = make_user("food-validation@example.com")
    before = int(time.time() * 1000)

    created = n.create_food_item(
        user,
        "  Творог   5% ",
        "g",
        calories=121.26,
        protein=18.04,
        fat=0,
    )
    after = int(time.time() * 1000)

    assert created["name"] == "Творог 5%"
    assert created["normalized_name"] == "творог 5%"
    assert created["default_unit"] == "g"
    assert created["calories"] == 121.3
    assert created["protein"] == 18.0
    assert created["fat"] == 0
    assert created["carbs"] is None
    assert isinstance(created["id"], str)
    assert uuid.UUID(created["id"]).version == 4
    assert isinstance(created["created_at"], int)
    assert isinstance(created["updated_at"], int)
    assert before <= created["created_at"] <= after
    assert created["created_at"] == created["updated_at"]

    # Duplicate by normalized name (case/whitespace/ё) returns candidates.
    duplicate = expect_error(
        lambda: n.create_food_item(user, "  творог 5% ", "g"),
        "FOOD_ITEM_EXISTS",
    )
    assert duplicate.candidates and duplicate.candidates[0]["id"] == created["id"]
    assert duplicate.hint

    # Default unit is g when omitted/blank.
    egg = n.create_food_item(user, "Яйцо", None, calories=70)
    assert egg["default_unit"] == "g"

    # Go-compatible positional nutrient mapping (keys present with None clear/persist None).
    positional = n.create_food_item(user, "Позиционный", "g", {"calories": 50.56, "protein": None})
    assert positional["calories"] == 50.6
    assert positional["protein"] is None

    # ё/е normalization and whitespace collapse.
    beet = n.create_food_item(user, "  Свёкла   варёная ", "g")
    assert beet["normalized_name"] == "свекла вареная"
    assert n.resolve_food_item(user, "свекла вареная").id == beet["id"]

    # Invalid name/unit/nutrients.
    expect_error(lambda: n.create_food_item(user, "   "), "INVALID_INPUT", "name is required")
    expect_error(lambda: n.create_food_item(user, "x" * 121), "INVALID_INPUT", "120")
    expect_error(lambda: n.create_food_item(user, "Bad unit", "kg"), "INVALID_INPUT", "default_unit")
    expect_error(lambda: n.create_food_item(user, "Bad cal", calories=-1), "INVALID_INPUT", "calories")
    expect_error(lambda: n.create_food_item(user, "Too cal", calories=10000.1), "INVALID_INPUT", "calories")
    expect_error(lambda: n.create_food_item(user, "Bad protein", protein=-0.1), "INVALID_INPUT", "protein")
    expect_error(lambda: n.create_food_item(user, "Bad fat", fat=1000.1), "INVALID_INPUT", "fat")
    expect_error(lambda: n.create_food_item(user, "Bad carbs", carbs="ten"), "INVALID_INPUT", "carbs")
    expect_error(lambda: n.create_food_item(user, "Bad bool", calories=True), "INVALID_INPUT", "calories")
    expect_error(lambda: n.create_food_item(user, "Bad nan", calories=math.nan), "INVALID_INPUT", "calories")
    expect_error(lambda: n.create_food_item(user, "Bad inf", calories=math.inf), "INVALID_INPUT", "calories")

    # Valid boundary nutrients are normalized to 1 decimal.
    boundary = n.create_food_item(
        user,
        "Границы",
        "ml",
        calories=10000,
        protein=1000,
        fat=0,
        carbs=10.06,
    )
    assert boundary["calories"] == 10000
    assert boundary["protein"] == 1000
    assert boundary["fat"] == 0
    assert boundary["carbs"] == 10.1

    # Omitted nutrients keep values; explicit null clears only that field.
    updated = n.update_food_item(
        user,
        created["id"],
        {"protein": 20, "calories": None},
    )
    assert updated["name"] == "Творог 5%"
    assert updated["default_unit"] == "g"
    assert updated["calories"] is None
    assert updated["protein"] == 20
    assert updated["fat"] == 0
    assert updated["carbs"] is None
    assert updated["created_at"] == created["created_at"]
    assert updated["updated_at"] >= created["updated_at"]

    cleared = n.update_food_item(
        user,
        created["id"],
        {"fat": None, "name": "Творог", "default_unit": "pcs", "calories": 0},
    )
    assert cleared["name"] == "Творог"
    assert cleared["normalized_name"] == "творог"
    assert cleared["default_unit"] == "pcs"
    assert cleared["calories"] == 0  # 0 is a value, not null
    assert cleared["protein"] == 20  # omitted keeps
    assert cleared["fat"] is None  # explicit null clears

    # Updating with an explicit null name/unit keeps the current ones.
    kept = n.update_food_item(user, created["id"], {"name": None, "default_unit": None})
    assert kept["name"] == "Творог"
    assert kept["default_unit"] == "pcs"

    # Rename collision.
    conflict = expect_error(
        lambda: n.update_food_item(user, egg["id"], {"name": "  творог "}),
        "FOOD_ITEM_EXISTS",
    )
    assert conflict.candidates[0]["id"] == created["id"]

    # Inactive/missing updates are not allowed.
    expect_error(lambda: n.update_food_item(user, "missing", {"name": "X"}), "FOOD_ITEM_NOT_FOUND")
    other = make_user("food-validation-other@example.com")
    expect_error(lambda: n.update_food_item(other, created["id"], {"name": "X"}), "FOOD_ITEM_NOT_FOUND")


def test_search_ranking_and_tombstone_filtering():
    user = make_user("food-search@example.com")
    exact = n.create_food_item(user, "Гречка", "g", calories=343)
    prefix = n.create_food_item(user, "Гречневая каша", "g")
    contains = n.create_food_item(user, "Каша с гречкой", "g")
    tokens = n.create_food_item(user, "Каша гречневая", "g")
    other = n.create_food_item(user, "Рис", "g")
    deleted = n.create_food_item(user, "Гречка удалённая", "g")
    n.delete_food_item(user, deleted["id"])

    results = n.search_food_items(user, "греч", limit=50)
    ids = [item["id"] for item in results]
    assert exact["id"] in ids
    assert exact["id"] == ids[0]
    assert prefix["id"] in ids
    assert contains["id"] in ids
    assert tokens["id"] in ids
    assert other["id"] not in ids
    assert deleted["id"] not in ids
    # Search value has snake_case keys and no normalized_name/is_active.
    assert "default_unit" in results[0]
    assert "normalized_name" not in results[0]
    assert "is_active" not in results[0]

    exact_results = n.search_food_items(user, "  ГРЕЧКА ")
    assert exact_results[0]["id"] == exact["id"]

    token_results = n.search_food_items(user, "каша греч")
    assert {item["id"] for item in token_results} == {
        prefix["id"],
        contains["id"],
        tokens["id"],
    }

    # Empty query lists active alphabetically; limit clamps.
    all_active = n.search_food_items(user, "", limit=2)
    assert len(all_active) == 2
    assert all(item["name"] != "Гречка удалённая" for item in all_active)

    # list_food_items includes tombstones for sync/admin.
    rows = n.list_food_items(user)
    assert any(row.id == deleted["id"] and not row.is_active for row in rows)


def test_meal_calculations_units_incomplete_and_no_conversion():
    user = make_user("meal-calc@example.com")
    curd = n.create_food_item(
        user,
        "Творог",
        "g",
        calories=121,
        protein=18,
        fat=5.2,
        carbs=3,
    )
    egg = n.create_food_item(
        user,
        "Яйцо",
        "pcs",
        calories=70,
        protein=6.5,
        fat=5,
        carbs=0.5,
    )
    milk = n.create_food_item(
        user,
        "Молоко",
        "ml",
        calories=60,
        protein=3,
    )

    meal = n.log_meal(
        user,
        {
            "date": "2026-12-01",
            "time": "08:30",
            "meal_type": "breakfast",
            "note": "  Дома  ",
            "items": [
                {"food_item": "творог", "amount": 150},
                {"food_item": egg["id"], "amount": 2, "unit": "pcs"},
                {"food_item": "Молоко", "amount": 250},
            ],
        },
    )
    assert meal["meal"]["date"] == "2026-12-01"
    assert meal["meal"]["time"] == "08:30"
    assert meal["meal"]["mealType"] == "breakfast"
    assert meal["meal"]["note"] == "Дома"
    assert meal["meal"]["source"] == "mcp"
    assert meal["meal"]["deletedAt"] is None
    assert len(meal["items"]) == 3

    by_food = {item["foodItemId"]: item for item in meal["items"]}
    curd_item = by_food[curd["id"]]
    assert curd_item["amount"] == 150
    assert curd_item["unit"] == "g"
    assert curd_item["calories"] == 181.5
    assert curd_item["protein"] == 27.0
    assert curd_item["fat"] == 7.8
    assert curd_item["carbs"] == 4.5
    assert curd_item["foodItem"]["defaultUnit"] == "g"
    assert curd_item["position"] == 1

    egg_item = by_food[egg["id"]]
    assert egg_item["calories"] == 140.0
    assert egg_item["protein"] == 13.0
    assert egg_item["fat"] == 10.0
    assert egg_item["carbs"] == 1.0

    milk_item = by_food[milk["id"]]
    assert milk_item["calories"] == 150.0
    assert milk_item["protein"] == 7.5
    assert milk_item["fat"] is None
    assert milk_item["carbs"] is None

    assert meal["calories"] == 471.5
    assert meal["calories_complete"] is True
    assert meal["protein"] == 47.5
    assert meal["protein_complete"] is True
    assert meal["fat"] == 17.8
    assert meal["fat_complete"] is False
    assert meal["carbs"] == 5.5
    assert meal["carbs_complete"] is False

    # A item in a different unit is unknown: no density/conversion data.
    mismatch = n.log_meal(
        user,
        {
            "date": "2026-12-01",
            "meal_type": "snack",
            "items": [{"food_item": curd["id"], "amount": 1, "unit": "ml"}],
        },
    )
    mismatch_item = mismatch["items"][0]
    assert mismatch_item["calories"] is None
    assert mismatch_item["protein"] is None
    assert mismatch["calories"] is None
    assert mismatch["calories_complete"] is False
    assert mismatch["protein"] is None
    assert mismatch["protein_complete"] is False

    # Amount rounding to 2 decimals before calculation.
    rounded = n.log_meal(
        user,
        {
            "date": "2026-12-02",
            "meal_type": "lunch",
            "items": [{"food_item": curd["id"], "amount": 123.456}],
        },
    )
    assert rounded["items"][0]["amount"] == 123.46
    # 121 * 1.2346 = 149.3866 -> 149.4
    assert rounded["items"][0]["calories"] == 149.4
    assert rounded["calories"] == 149.4

    # Removing all items leaves totals unknown/incomplete.
    n.delete_meal_item(user, meal["items"][0]["id"])
    n.delete_meal_item(user, meal["items"][1]["id"])
    n.delete_meal_item(user, meal["items"][2]["id"])
    empty = n.get_meal(user, meal["meal"]["id"])
    assert empty["items"] == []
    assert empty["calories"] is None
    assert empty["calories_complete"] is False

    # Validation failures do not create partial meals.
    count_before = Meal.objects.count()
    expect_error(
        lambda: n.log_meal(
            user,
            {"date": "2026-12-01", "meal_type": "lunch", "items": []},
        ),
        "INVALID_INPUT",
        "at least one",
    )
    expect_error(
        lambda: n.log_meal(
            user,
            {"date": "2026-13-01", "meal_type": "lunch", "items": [{"food_item": curd["id"], "amount": 1}]},
        ),
        "INVALID_INPUT",
        "date",
    )
    expect_error(
        lambda: n.log_meal(
            user,
            {"date": "2026-12-01", "time": "8:30", "meal_type": "lunch", "items": [{"food_item": curd["id"], "amount": 1}]},
        ),
        "INVALID_INPUT",
        "time",
    )
    expect_error(
        lambda: n.log_meal(
            user,
            {"date": "2026-12-01", "meal_type": "brunch", "items": [{"food_item": curd["id"], "amount": 1}]},
        ),
        "INVALID_INPUT",
        "meal_type",
    )
    expect_error(
        lambda: n.log_meal(
            user,
            {"date": "2026-12-01", "meal_type": "lunch", "note": "x" * 2001, "items": [{"food_item": curd["id"], "amount": 1}]},
        ),
        "INVALID_INPUT",
        "note",
    )
    expect_error(
        lambda: n.log_meal(
            user,
            {
                "date": "2026-12-01",
                "meal_type": "lunch",
                "items": [
                    {"food_item": curd["id"], "amount": 1},
                    {"food_item": "Творог", "amount": 2},
                ],
            },
        ),
        "INVALID_INPUT",
        "appears twice",
    )
    expect_error(
        lambda: n.log_meal(
            user,
            {"date": "2026-12-01", "meal_type": "lunch", "items": [{"food_item": curd["id"], "amount": 1}] * 101},
        ),
        "INVALID_INPUT",
        "at most 100",
    )
    assert Meal.objects.count() == count_before


def test_amount_limits_and_timestamps():
    user = make_user("amount-limits@example.com")
    food = n.create_food_item(user, "Продукт", "g")

    assert n.validate_amount(100000) == 100000
    assert n.validate_amount(12.346) == 12.35
    for bad in (0, -1, 100000.001, math.nan, math.inf, -math.inf, "5", True, None):
        expect_error(lambda b=bad: n.validate_amount(b), "INVALID_INPUT", "amount")

    meal = n.log_meal(
        user,
        {
            "date": "2026-12-03",
            "meal_type": "snack",
            "items": [{"food_item": food["id"], "amount": 100000}],
        },
    )
    assert meal["items"][0]["amount"] == 100000
    assert meal["meal"]["id"] != meal["items"][0]["id"]
    assert isinstance(meal["meal"]["createdAt"], int)
    assert meal["meal"]["createdAt"] == meal["items"][0]["createdAt"]

    # Updating the catalog keeps created_at and advances updated_at.
    food_row = FoodItem.objects.get(pk=food["id"])
    old_created = food_row.created_at
    old_updated = food_row.updated_at
    n.update_food_item(user, food["id"], {"name": "Продукт 2"})
    food_row.refresh_from_db()
    assert food_row.created_at == old_created
    assert food_row.updated_at >= old_updated


def test_meal_crud_replace_positions_soft_delete_snapshots_and_ownership():
    user = make_user("meal-crud@example.com")
    other = make_user("meal-crud-other@example.com")
    a = n.create_food_item(user, "А", "g", calories=100)
    b = n.create_food_item(user, "Б", "g", calories=200)
    c = n.create_food_item(user, "В", "g", calories=300)

    meal = n.log_meal(
        user,
        {
            "date": "2026-12-04",
            "time": "12:00",
            "meal_type": "lunch",
            "note": "обед",
            "items": [
                {"food_item": a["id"], "amount": 100},
                {"food_item": b["id"], "amount": 50},
            ],
        },
    )
    meal_id = meal["meal"]["id"]
    a_item_id = meal["items"][0]["id"]
    b_item_id = meal["items"][1]["id"]

    # Replace the full item list: b keeps its row id, a is soft-deleted, c added.
    before_snapshot = n.meal_snapshot(user, meal_id)
    updated = n.update_meal(
        user,
        meal_id,
        {
            "note": "ужин",
            "time": "19:30",
            "meal_type": "dinner",
            "date": "2026-12-05",
            "items": [
                {"id": b_item_id, "food_item": b["id"], "amount": 75, "unit": "g"},
                {"food_item": c["id"], "amount": 2, "unit": "g"},
            ],
        },
    )
    assert updated["meal"]["note"] == "ужин"
    assert updated["meal"]["time"] == "19:30"
    assert updated["meal"]["mealType"] == "dinner"
    assert updated["meal"]["date"] == "2026-12-05"
    assert len(updated["items"]) == 2
    kept = [item for item in updated["items"] if item["foodItemId"] == b["id"]][0]
    assert kept["id"] == b_item_id
    assert kept["position"] == 1
    assert kept["amount"] == 75
    added = [item for item in updated["items"] if item["foodItemId"] == c["id"]][0]
    assert added["position"] == 2
    assert added["id"] not in (a_item_id, b_item_id)
    assert updated["calories"] == 75 * 2 + 2 * 3  # 150 + 6
    assert updated["calories_complete"] is True

    a_row = MealItem.objects.get(pk=a_item_id)
    assert a_row.deleted_at is not None
    assert a_row.updated_at == a_row.deleted_at

    # Empty replacement is refused; explicit null items is ignored.
    expect_error(
        lambda: n.update_meal(user, meal_id, {"items": []}),
        "INVALID_INPUT",
        "at least one",
    )
    unchanged = n.update_meal(user, meal_id, {"items": None, "note": "без замены"})
    assert unchanged["meal"]["note"] == "без замены"
    assert len(unchanged["items"]) == 2

    # add_meal_item updates an existing active food in place and appends new ones.
    added_b = n.add_meal_item(user, meal_id, b["id"], 80, "g")
    assert added_b["id"] == b_item_id
    assert added_b["amount"] == 80
    new_a = n.add_meal_item(user, meal_id, a["id"], 10, "g")
    assert new_a["id"] != a_item_id  # old row is a soft-deleted tombstone
    assert new_a["position"] == 3

    updated_item = n.update_meal_item(user, new_a["id"], amount=15, unit="g")
    assert updated_item["amount"] == 15
    assert updated_item["updatedAt"] >= updated_item["createdAt"]
    deleted_item = n.delete_meal_item(user, new_a["id"])
    assert deleted_item["meal_item_id"] == new_a["id"]
    assert MealItem.objects.get(pk=new_a["id"]).deleted_at is not None

    # list_meals previews, ordering, range and limit.
    second = n.log_meal(
        user,
        {
            "date": "2026-12-06",
            "time": "09:00",
            "meal_type": "breakfast",
            "items": [{"food_item": a["id"], "amount": 50}],
        },
    )
    listed = n.list_meals(user, {"from": "2026-12-05", "to": "2026-12-06", "limit": 1})
    assert listed["ok"] is True
    assert listed["has_more"] is True
    assert len(listed["items"]) == 1
    assert listed["items"][0]["id"] == second["meal"]["id"]
    assert listed["items"][0]["meal_type"] == "breakfast"
    assert listed["items"][0]["item_count"] == 1
    assert listed["items"][0]["items"][0]["name"] == "А"
    assert listed["items"][0]["calories"] == 50
    assert listed["items"][0]["calories_complete"] is True

    all_listed = n.list_meals(user, from_date="2026-12-04", to_date="2026-12-06")
    assert [item["id"] for item in all_listed["items"]] == [
        second["meal"]["id"],
        meal_id,
    ]
    assert n.latest_meal(user)["meal"]["id"] == second["meal"]["id"]
    expect_error(lambda: n.list_meals(user, {"from": "bad"}), "INVALID_INPUT", "from")
    expect_error(lambda: n.list_meals(user, {"to": "bad"}), "INVALID_INPUT", "to")

    # Ownership: another user cannot read or mutate any objects.
    expect_error(lambda: n.get_meal(other, meal_id), "MEAL_NOT_FOUND")
    expect_error(lambda: n.update_meal(other, meal_id, {"note": "hack"}), "MEAL_NOT_FOUND")
    expect_error(lambda: n.delete_meal(other, meal_id), "MEAL_NOT_FOUND")
    expect_error(lambda: n.add_meal_item(other, meal_id, a["id"], 1), "MEAL_NOT_FOUND")
    expect_error(lambda: n.update_meal_item(other, b_item_id, 999), "MEAL_ITEM_NOT_FOUND")
    expect_error(lambda: n.delete_meal_item(other, b_item_id), "MEAL_ITEM_NOT_FOUND")
    expect_error(
        lambda: n.create_food_item_and_add_to_meal(other, meal_id, "Чужой", 1),
        "MEAL_NOT_FOUND",
    )
    assert n.get_meal(user, meal_id)["meal"]["note"] == "без замены"

    # Soft delete hides from get/list but keeps snapshot and history.
    before_delete = n.meal_snapshot(user, meal_id)
    deleted = n.soft_delete_meal(user, meal_id)
    assert deleted["meal_id"] == meal_id
    assert deleted["meal"]["deletedAt"] == deleted["deleted_at"]
    assert deleted["meal"]["updatedAt"] == deleted["deleted_at"]
    expect_error(lambda: n.get_meal(user, meal_id), "MEAL_NOT_FOUND")
    assert all(item["id"] != meal_id for item in n.list_meals(user)["items"])
    deleted_snapshot = n.meal_snapshot(user, meal_id)
    assert deleted_snapshot["meal"]["deletedAt"] is not None
    expect_error(lambda: n.soft_delete_meal(user, meal_id), "MEAL_NOT_FOUND")

    # Undo soft delete via snapshot before deletion.
    # Restore the earlier snapshot (before the item replacement) exactly.
    n.restore_meal_snapshot(user, before_snapshot)
    restored = n.get_meal(user, meal_id)
    assert restored["meal"]["note"] == "обед"
    assert restored["meal"]["date"] == "2026-12-04"
    assert [item["id"] for item in restored["items"]] == [a_item_id, b_item_id]
    assert restored["items"][0]["amount"] == 100
    assert restored["items"][1]["amount"] == 50
    # Restore the deletion snapshot with deletedAt set, then an active snapshot.
    n.restore_meal_snapshot(user, deleted_snapshot)
    expect_error(lambda: n.get_meal(user, meal_id), "MEAL_NOT_FOUND")
    n.restore_meal_snapshot(user, before_delete)
    assert n.get_meal(user, meal_id)["meal"]["id"] == meal_id

    # Hard delete removes meal and items; restoring it raises MEAL_NOT_FOUND.
    n.hard_delete_meal(user, meal_id)
    assert not Meal.objects.filter(pk=meal_id).exists()
    assert not MealItem.objects.filter(meal_id=meal_id).exists()
    expect_error(
        lambda: n.restore_meal_snapshot(user, before_delete),
        "MEAL_NOT_FOUND",
        "Cannot undo",
    )
    # Hard deleting again / missing user is a no-op.
    assert n.hard_delete_meal(user, meal_id) is None
    assert n.meal_snapshot(user, meal_id) is None
    assert n.restore_meal_snapshot(user, {"meal": {}}) is None


def test_food_delete_tombstone_history_resolve_ambiguity_and_undo():
    user = make_user("food-delete@example.com")
    curd = n.create_food_item(user, "Творог", "g", calories=121)
    milk = n.create_food_item(user, "Молоко", "ml", calories=60)
    chicken_breast = n.create_food_item(user, "Куриная грудка", "g", calories=165)
    chicken_leg = n.create_food_item(user, "Куриная ножка", "g", calories=180)

    meal = n.log_meal(
        user,
        {
            "date": "2026-12-07",
            "meal_type": "breakfast",
            "items": [
                {"food_item": curd["id"], "amount": 100},
                {"food_item": milk["id"], "amount": 200},
            ],
        },
    )
    meal_id = meal["meal"]["id"]

    assert n.food_item_uses(user, milk["id"]) == 1
    deleted = n.delete_food_item(user, milk["id"])
    assert deleted["id"] == milk["id"]
    assert FoodItem.objects.get(pk=milk["id"]).is_active is False
    assert all(item["id"] != milk["id"] for item in n.search_food_items(user, "молоко"))
    assert all(row.is_active is False for row in n.list_food_items(user) if row.id == milk["id"])

    # Deleted food is not resolvable for new entries.
    expect_error(lambda: n.resolve_food_item(user, milk["id"]), "FOOD_ITEM_NOT_FOUND")
    expect_error(lambda: n.resolve_food_item(user, "Молоко"), "FOOD_ITEM_NOT_FOUND")
    expect_error(
        lambda: n.log_meal(
            user,
            {
                "date": "2026-12-07",
                "meal_type": "snack",
                "items": [{"food_item": milk["id"], "amount": 100}],
            },
        ),
        "FOOD_ITEM_NOT_FOUND",
    )
    expect_error(lambda: n.update_food_item(user, milk["id"], {"name": "X"}), "FOOD_ITEM_NOT_FOUND")
    expect_error(lambda: n.delete_food_item(user, milk["id"]), "FOOD_ITEM_NOT_FOUND")

    # Historical meal keeps the name and values.
    historic = n.get_meal(user, meal_id)
    milk_item = [item for item in historic["items"] if item["foodItemId"] == milk["id"]][0]
    assert milk_item["foodItem"]["name"] == "Молоко"
    assert milk_item["calories"] == 120.0
    assert historic["calories"] == 241.0

    # Recreating the same normalized name reactivates the tombstone row/id.
    old_created = FoodItem.objects.get(pk=milk["id"]).created_at
    recreated = n.create_food_item(user, "  молоко ", "ml", calories=65, protein=3.3)
    assert recreated["id"] == milk["id"]
    assert recreated["name"] == "молоко"
    assert recreated["calories"] == 65
    assert recreated["protein"] == 3.3
    assert recreated["created_at"] == old_created
    assert FoodItem.objects.get(pk=milk["id"]).is_active is True
    assert [item["calories"] for item in n.get_meal(user, meal_id)["items"] if item["foodItemId"] == milk["id"]] == [130.0]

    # Resolution: id, exact normalized name, unique token, ambiguous, unknown.
    assert n.resolve_food_item(user, chicken_breast["id"]).id == chicken_breast["id"]
    assert n.resolve_food_item(user, "  куриная   ГРУДКА ").id == chicken_breast["id"]
    assert n.resolve_food_item(user, "грудка").id == chicken_breast["id"]
    ambiguous = expect_error(lambda: n.resolve_food_item(user, "куриная"), "AMBIGUOUS_FOOD_ITEM")
    assert {candidate["id"] for candidate in ambiguous.candidates} == {
        chicken_breast["id"],
        chicken_leg["id"],
    }
    assert ambiguous.hint
    expect_error(lambda: n.resolve_food_item(user, "неизвестный"), "FOOD_ITEM_NOT_FOUND")
    expect_error(lambda: n.resolve_food_item(user, "   "), "INVALID_INPUT", "food_item")

    # Other user cannot resolve or delete this user's products by id.
    other = make_user("food-delete-other@example.com")
    expect_error(lambda: n.resolve_food_item(other, chicken_breast["id"]), "FOOD_ITEM_NOT_FOUND")
    expect_error(lambda: n.delete_food_item(other, chicken_breast["id"]), "FOOD_ITEM_NOT_FOUND")

    # Food snapshots and undo behavior.
    before = n.food_item_snapshot(user, curd["id"])
    assert before["kind"] == "food_item"
    assert before["foodItem"]["isActive"] is True
    assert before["foodItem"]["calories"] == 121
    n.update_food_item(user, curd["id"], {"name": "Творог новый", "calories": None, "protein": 15})
    after = n.food_item_snapshot(user, curd["id"])
    assert after["foodItem"]["name"] == "Творог новый"
    assert after["foodItem"]["calories"] is None
    n.restore_food_item_snapshot(user, before)
    restored = n.food_item_snapshot(user, curd["id"])
    assert restored["foodItem"]["name"] == "Творог"
    assert restored["foodItem"]["calories"] == 121
    assert restored["foodItem"]["protein"] is None
    assert restored["foodItem"]["isActive"] is True

    # Delete + restore snapshot reactivates.
    n.delete_food_item(user, curd["id"])
    assert n.food_item_snapshot(user, curd["id"])["foodItem"]["isActive"] is False
    n.restore_food_item_snapshot(user, before)
    assert n.food_item_snapshot(user, curd["id"])["foodItem"]["isActive"] is True

    # Undo create: unused item is hard deleted, used item is tombstoned.
    unused = n.create_food_item(user, "Без использования", "g")
    n.undo_create_food_item(user, unused["id"])
    assert not FoodItem.objects.filter(pk=unused["id"]).exists()
    n.undo_create_food_item(user, curd["id"])
    assert FoodItem.objects.get(pk=curd["id"]).is_active is False
    assert FoodItem.objects.filter(pk=curd["id"]).exists()
    assert n.food_item_snapshot(other, curd["id"]) is None
    assert n.restore_food_item_snapshot(other, before) is None


def test_create_food_item_and_add_to_meal_atomic():
    user = make_user("food-meal-atomic@example.com")
    base = n.log_meal(
        user,
        {
            "date": "2026-12-08",
            "meal_type": "breakfast",
            "items": [{"food_item": n.create_food_item(user, "База", "g", calories=100)["id"], "amount": 50}],
        },
    )
    meal_id = base["meal"]["id"]
    foods_before = FoodItem.objects.count()

    result = n.create_food_item_and_add_to_meal(
        user,
        meal_id,
        "  Овсянка ",
        80,
        default_unit="g",
        calories=370,
        protein=13,
    )
    assert result["created"] is True
    assert result["food_item"]["name"] == "Овсянка"
    assert result["item"]["foodItemId"] == result["food_item"]["id"]
    assert result["item"]["position"] == 2
    assert result["item"]["calories"] == 296.0
    assert result["meal"]["calories"] == 346.0
    assert result["meal"]["calories_complete"] is True
    assert result["meal"]["protein"] == 10.4
    assert result["meal"]["protein_complete"] is False
    oatmeal_id = result["food_item"]["id"]

    # Reuses active catalog row and updates existing item atomically.
    again = n.create_food_item_and_add_to_meal(
        user,
        meal_id,
        "овсянка",
        100,
        default_unit="g",
        calories=999,  # active row is reused unchanged
    )
    assert again["created"] is False
    assert again["food_item"]["id"] == oatmeal_id
    assert again["food_item"]["calories"] == 370
    assert again["item"]["id"] == result["item"]["id"]
    assert again["item"]["amount"] == 100
    assert FoodItem.objects.count() == foods_before + 1

    # Invalid amount/meal/nutrients roll back the catalog creation too.
    expect_error(
        lambda: n.create_food_item_and_add_to_meal(user, meal_id, "Плохое количество", 0),
        "INVALID_INPUT",
    )
    expect_error(
        lambda: n.create_food_item_and_add_to_meal(user, meal_id, "Плохие калории", 10, calories=-1),
        "INVALID_INPUT",
    )
    expect_error(
        lambda: n.create_food_item_and_add_to_meal(user, "missing-meal", "Без приёма", 10),
        "MEAL_NOT_FOUND",
    )
    assert not FoodItem.objects.filter(normalized_name__in=["плохое количество", "плохие калории", "без приёма"]).exists()

    # Reactivates a deleted row with the same normalized name.
    n.delete_food_item(user, base["items"][0]["foodItemId"])
    base_food_id = base["items"][0]["foodItemId"]
    revived = n.create_food_item_and_add_to_meal(
        user,
        meal_id,
        "База",
        25,
        default_unit="g",
        calories=111,
    )
    assert revived["food_item"]["id"] == base_food_id
    assert revived["food_item"]["calories"] == 111
    assert revived["item"]["calories"] == 27.8


def test_sync_apply_merge_tombstones_ownership_state_and_timestamps():
    user = make_user("sync-user@example.com")
    other = make_user("sync-other@example.com")
    food_id = "11111111-2222-4333-8444-555555555551"
    alias_food_id = "11111111-2222-4333-8444-555555555552"
    meal_id = "11111111-2222-4333-8444-555555555553"
    alias_meal_id = "11111111-2222-4333-8444-555555555554"
    item_id = "11111111-2222-4333-8444-555555555555"
    alias_item_id = "11111111-2222-4333-8444-555555555556"

    n.apply_sync_nutrition(
        user,
        {
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 343,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 100,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-03",
                        "time": "13:00",
                        "mealType": "lunch",
                        "note": "sync",
                        "createdAt": 100,
                        "updatedAt": 100,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 180,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 100,
                        }
                    ],
                }
            ],
        },
    )
    state = n.get_sync_state(user)
    assert len(state["foodItems"]) == 1
    assert len(state["meals"]) == 1
    synced_food = state["foodItems"][0]
    assert synced_food["id"] == food_id
    assert synced_food["calories"] == 343
    assert synced_food["isActive"] is True
    assert synced_food["createdAt"] == 100
    assert synced_food["updatedAt"] == 100
    assert "normalizedName" in synced_food
    bundle = state["meals"][0]
    assert bundle["meal"]["source"] == "web"
    assert bundle["meal"]["createdAt"] == 100
    assert bundle["calories"] == 617.4
    assert bundle["calories_complete"] is True
    assert bundle["items"][0]["calories"] == 617.4

    # Same normalized name from another device remaps meal references.
    n.apply_sync_nutrition(
        user,
        {
            "foodItems": [
                {
                    "id": alias_food_id,
                    "name": "  гречка ",
                    "defaultUnit": "g",
                    "isActive": True,
                    "createdAt": 110,
                    "updatedAt": 110,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": alias_meal_id,
                        "date": "2026-12-03",
                        "mealType": "dinner",
                        "createdAt": 110,
                        "updatedAt": 110,
                    },
                    "items": [
                        {
                            "id": alias_item_id,
                            "foodItemId": alias_food_id,
                            "position": 1,
                            "amount": 120,
                            "unit": "g",
                            "createdAt": 110,
                            "updatedAt": 110,
                        }
                    ],
                }
            ],
        },
    )
    state = n.get_sync_state(user)
    assert len(state["foodItems"]) == 1
    assert state["foodItems"][0]["id"] == food_id
    # Alias newer timestamp updated canonical fields via patch (omitted calories kept).
    assert state["foodItems"][0]["calories"] == 343
    assert state["foodItems"][0]["updatedAt"] == 110
    alias_bundle = [b for b in state["meals"] if b["meal"]["id"] == alias_meal_id][0]
    assert alias_bundle["items"][0]["foodItemId"] == food_id
    assert alias_bundle["calories"] == 411.6
    assert not FoodItem.objects.filter(pk=alias_food_id).exists()

    # Nutrient patch: omitted keeps, explicit null clears; older update ignored.
    n.apply_sync_nutrition(
        user,
        {
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "fat": 2.5,
                    "protein": 13,
                    "carbs": 71.6,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 120,
                }
            ]
        },
    )
    food_value = n.get_sync_state(user)["foodItems"][0]
    assert food_value["calories"] == 343
    assert food_value["protein"] == 13
    assert food_value["fat"] == 2.5
    assert food_value["carbs"] == 71.6
    assert food_value["updatedAt"] == 120

    n.apply_sync_nutrition(
        user,
        {
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 999,
                    "fat": None,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 130,
                }
            ]
        },
    )
    food_value = n.get_sync_state(user)["foodItems"][0]
    assert food_value["calories"] == 999
    assert food_value["protein"] == 13  # omitted keeps
    assert food_value["fat"] is None  # explicit null clears
    assert food_value["carbs"] == 71.6  # omitted keeps
    assert food_value["updatedAt"] == 130

    n.apply_sync_nutrition(
        user,
        {
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Старое имя",
                    "defaultUnit": "g",
                    "calories": 1,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 110,
                }
            ]
        },
    )
    food_value = n.get_sync_state(user)["foodItems"][0]
    assert food_value["name"] == "Гречка"
    assert food_value["calories"] == 999
    assert food_value["updatedAt"] == 130

    # Tombstones win over stale copies.
    n.apply_sync_nutrition(user, {"deletedMealIds": [meal_id]})
    state = n.get_sync_state(user)
    deleted_bundle = [b for b in state["meals"] if b["meal"]["id"] == meal_id][0]
    assert deleted_bundle["meal"]["deletedAt"] is not None
    deleted_at = deleted_bundle["meal"]["deletedAt"]

    n.apply_sync_nutrition(
        user,
        {
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-03",
                        "mealType": "lunch",
                        "createdAt": 100,
                        "updatedAt": 105,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 180,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 105,
                        }
                    ],
                }
            ]
        },
    )
    deleted_bundle = [
        b for b in n.get_sync_state(user)["meals"] if b["meal"]["id"] == meal_id
    ][0]
    assert deleted_bundle["meal"]["deletedAt"] == deleted_at
    expect_error(lambda: n.get_meal(user, meal_id), "MEAL_NOT_FOUND")
    # Delete a single meal item; stale copy must not resurrect it.
    n.apply_sync_nutrition(user, {"deletedMealItemIds": [alias_item_id]})
    alias_bundle = [
        b for b in n.get_sync_state(user)["meals"] if b["meal"]["id"] == alias_meal_id
    ][0]
    assert alias_bundle["items"][0]["deletedAt"] is not None
    item_deleted_at = alias_bundle["items"][0]["deletedAt"]
    n.apply_sync_nutrition(
        user,
        {
            "meals": [
                {
                    "meal": {
                        "id": alias_meal_id,
                        "date": "2026-12-03",
                        "mealType": "dinner",
                        "createdAt": 110,
                        "updatedAt": 999,
                    },
                    "items": [
                        {
                            "id": alias_item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 500,
                            "unit": "g",
                            "createdAt": 110,
                            "updatedAt": 999,
                        }
                    ],
                }
            ]
        },
    )
    alias_bundle = [
        b for b in n.get_sync_state(user)["meals"] if b["meal"]["id"] == alias_meal_id
    ][0]
    assert alias_bundle["items"][0]["deletedAt"] == item_deleted_at
    assert alias_bundle["items"][0]["amount"] == 120

    # Sync may reference an existing owned food not included in foodItems.
    mcp_food = n.create_food_item(user, "Овсянка", "g", calories=370)
    sync_meal_id = "22222222-3333-4444-8555-666666666661"
    sync_item_id = "22222222-3333-4444-8555-666666666662"
    n.apply_sync_nutrition(
        user,
        {
            "meals": [
                {
                    "meal": {
                        "id": sync_meal_id,
                        "date": "2026-12-04",
                        "mealType": "breakfast",
                        "createdAt": 200,
                        "updatedAt": 200,
                    },
                    "items": [
                        {
                            "id": sync_item_id,
                            "foodItemId": mcp_food["id"],
                            "position": 1,
                            "amount": 50,
                            "unit": "g",
                            "createdAt": 200,
                            "updatedAt": 200,
                        }
                    ],
                }
            ]
        },
    )
    synced = n.get_meal(user, sync_meal_id)
    assert synced["calories"] == 185.0
    assert synced["items"][0]["foodItemId"] == mcp_food["id"]

    # Unknown referenced food is rejected.
    expect_error(
        lambda: n.apply_sync_nutrition(
            user,
            {
                "meals": [
                    {
                        "meal": {
                            "id": "22222222-3333-4444-8555-666666666663",
                            "date": "2026-12-04",
                            "mealType": "snack",
                            "createdAt": 200,
                            "updatedAt": 200,
                        },
                        "items": [
                            {
                                "id": "22222222-3333-4444-8555-666666666664",
                                "foodItemId": "22222222-3333-4444-8555-666666666669",
                                "position": 1,
                                "amount": 10,
                                "unit": "g",
                            }
                        ],
                    }
                ]
            },
        ),
        "INVALID_INPUT",
        "Unknown food item",
    )

    # Ownership conflicts: foreign food item id, foreign meal id, foreign item id,
    # and foreign referenced food; whole operation is atomic.
    other_food = n.create_food_item(other, "Чужая еда", "g")
    expect_error(
        lambda: n.apply_sync_nutrition(
            user,
            {
                "foodItems": [
                    {
                        "id": other_food["id"],
                        "name": "Захват",
                        "defaultUnit": "g",
                        "isActive": True,
                        "createdAt": 1,
                        "updatedAt": 1,
                    }
                ]
            },
        ),
        "FOOD_ITEM_ID_CONFLICT",
    )
    expect_error(
        lambda: n.apply_sync_nutrition(
            user,
            {
                "meals": [
                    {
                        "meal": {
                            "id": "22222222-3333-4444-8555-666666666665",
                            "date": "2026-12-04",
                            "mealType": "snack",
                            "createdAt": 200,
                            "updatedAt": 200,
                        },
                        "items": [
                            {
                                "id": "22222222-3333-4444-8555-666666666666",
                                "foodItemId": other_food["id"],
                                "position": 1,
                                "amount": 10,
                                "unit": "g",
                            }
                        ],
                    }
                ]
            },
        ),
        "FOOD_ITEM_ID_CONFLICT",
    )

    other_meal = n.log_meal(
        other,
        {
            "date": "2026-12-04",
            "meal_type": "lunch",
            "items": [{"food_item": other_food["id"], "amount": 10}],
        },
    )
    other_meal_id = other_meal["meal"]["id"]
    other_item_id = other_meal["items"][0]["id"]
    new_food_id = "99999999-1111-4222-8333-444444444444"
    expect_error(
        lambda: n.apply_sync_nutrition(
            user,
            {
                "foodItems": [
                    {
                        "id": new_food_id,
                        "name": "Не должна сохраниться",
                        "defaultUnit": "g",
                        "isActive": True,
                        "createdAt": 1,
                        "updatedAt": 1,
                    }
                ],
                "deletedMealIds": [other_meal_id],
            },
        ),
        "MEAL_ID_CONFLICT",
    )
    assert not FoodItem.objects.filter(pk=new_food_id).exists()
    expect_error(
        lambda: n.apply_sync_nutrition(user, {"deletedMealItemIds": [other_item_id]}),
        "MEAL_ITEM_ID_CONFLICT",
    )
    expect_error(
        lambda: n.apply_sync_nutrition(
            user,
            {
                "meals": [
                    {
                        "meal": {
                            "id": other_meal_id,
                            "date": "2026-12-04",
                            "mealType": "lunch",
                            "createdAt": 1,
                            "updatedAt": 999,
                        },
                        "items": [],
                    }
                ]
            },
        ),
        "MEAL_ID_CONFLICT",
    )

    # Note merging and item clone when incoming item id belongs to another meal.
    merge_meal = n.log_meal(
        user,
        {
            "date": "2026-12-09",
            "meal_type": "lunch",
            "note": "A",
            "items": [{"food_item": mcp_food["id"], "amount": 10}],
        },
    )
    merge_id = merge_meal["meal"]["id"]
    n.apply_sync_nutrition(
        user,
        {
            "meals": [
                {
                    "meal": {
                        "id": merge_id,
                        "date": "2026-12-09",
                        "mealType": "lunch",
                        "note": "B",
                        "createdAt": merge_meal["meal"]["createdAt"],
                        "updatedAt": merge_meal["meal"]["updatedAt"] + 1000,
                    },
                    "items": [],
                }
            ]
        },
    )
    assert n.get_meal(user, merge_id)["meal"]["note"] == "A\n\n---\n\nB"

    source_meal = n.log_meal(
        user,
        {
            "date": "2026-12-10",
            "meal_type": "snack",
            "items": [{"food_item": mcp_food["id"], "amount": 20}],
        },
    )
    target_meal = n.log_meal(
        user,
        {
            "date": "2026-12-11",
            "meal_type": "snack",
            "items": [{"food_item": n.create_food_item(user, "Другое", "g")["id"], "amount": 5}],
        },
    )
    reused_item_id = source_meal["items"][0]["id"]
    n.apply_sync_nutrition(
        user,
        {
            "meals": [
                {
                    "meal": {
                        "id": target_meal["meal"]["id"],
                        "date": "2026-12-11",
                        "mealType": "snack",
                        "createdAt": target_meal["meal"]["createdAt"],
                        "updatedAt": target_meal["meal"]["updatedAt"],
                    },
                    "items": [
                        {
                            "id": reused_item_id,
                            "foodItemId": mcp_food["id"],
                            "position": 1,
                            "amount": 30,
                            "unit": "g",
                            "createdAt": 500,
                            "updatedAt": 500,
                        }
                    ],
                }
            ]
        },
    )
    # Original item stays in its meal, target gets a deterministic clone with a new id.
    assert MealItem.objects.filter(pk=reused_item_id, meal_id=source_meal["meal"]["id"]).exists()
    target_items = MealItem.objects.filter(
        meal_id=target_meal["meal"]["id"],
        food_id=mcp_food["id"],
        deleted_at__isnull=True,
    )
    assert target_items.count() == 1
    cloned_item = target_items.first()
    assert cloned_item.id != reused_item_id
    assert cloned_item.amount == 30
    # The unrelated pre-existing item in the target meal stays untouched.
    assert MealItem.objects.filter(meal_id=target_meal["meal"]["id"], deleted_at__isnull=True).count() == 2

    # Shape validation.
    expect_error(
        lambda: n.apply_sync_nutrition(user, {"foodItems": "nope"}),
        "INVALID_INPUT",
        "foodItems",
    )
    expect_error(
        lambda: n.apply_sync_nutrition(user, {"deletedMealIds": [""]}),
        "INVALID_INPUT",
        "deletedMealIds",
    )

    # Convenience wrapper applies and returns state.
    state = n.sync_nutrition(user, {"foodItems": [], "meals": []})
    assert state["foodItems"]
    assert state["meals"]
    assert isinstance(state["syncedAt"], int)

    # Food tombstones are synced in state and hidden from search/resolve.
    n.apply_sync_nutrition(
        user,
        {
            "foodItems": [
                {
                    "id": mcp_food["id"],
                    "name": "Овсянка",
                    "defaultUnit": "g",
                    "calories": 370,
                    "isActive": False,
                    "createdAt": 200,
                    "updatedAt": mcp_food["updated_at"] + 1000,
                }
            ]
        },
    )
    dead_food = [f for f in n.get_sync_state(user)["foodItems"] if f["id"] == mcp_food["id"]][0]
    assert dead_food["isActive"] is False
    assert all(item["id"] != mcp_food["id"] for item in n.search_food_items(user, "овсянка"))
    expect_error(lambda: n.resolve_food_item(user, mcp_food["id"]), "FOOD_ITEM_NOT_FOUND")


def test_user_today_and_meal_item_time_validation():
    user = make_user("today@example.com")
    import datetime as dt

    now = dt.datetime(2026, 12, 31, 23, 30, tzinfo=dt.timezone.utc)
    # Europe/Moscow is UTC+3, so 2026-12-31 23:30 UTC is already 2027-01-01.
    assert n.user_today(user, now=now) == "2027-01-01"
    assert n.valid_time("00:00") is True
    assert n.valid_time("23:59") is True
    assert n.valid_time("24:00") is False
    assert n.valid_time("12:60") is False
    assert n.valid_time("9:30") is False
    assert n.valid_time(None) is False
    assert n.is_date_key("2026-02-28") is True
    assert n.is_date_key("2026-02-30") is False
    assert n.is_date_key("2026-2-3") is False


def test_account_cleanup_removes_all_nutrition_rows_only_for_user():
    user = make_user("cleanup@example.com")
    other = make_user("cleanup-other@example.com")
    food = n.create_food_item(user, "Еда", "g", calories=100)
    meal = n.log_meal(
        user,
        {
            "date": "2026-12-12",
            "meal_type": "lunch",
            "items": [{"food_item": food["id"], "amount": 50}],
        },
    )
    other_food = n.create_food_item(other, "Чужая", "g", calories=100)
    other_meal = n.log_meal(
        other,
        {
            "date": "2026-12-12",
            "meal_type": "lunch",
            "items": [{"food_item": other_food["id"], "amount": 10}],
        },
    )

    # Tombstoned rows are removed too, not left behind.
    n.delete_food_item(user, n.create_food_item(user, "Удалённая еда", "g")["id"])
    counts = n.delete_user_nutrition_data(user)
    assert counts["meal_items"] >= 1
    assert counts["meals"] >= 1
    assert counts["food_items"] >= 2
    assert not FoodItem.objects.filter(owner_id=user.id).exists()
    assert not Meal.objects.filter(owner_id=user.id).exists()
    assert not MealItem.objects.filter(meal__owner_id=user.id).exists()
    # Other user's data is untouched.
    assert FoodItem.objects.filter(owner_id=other.id).count() == 1
    assert Meal.objects.filter(owner_id=other.id).count() == 1
    assert MealItem.objects.filter(meal_id=other_meal["meal"]["id"]).count() == 1
    assert n.get_meal(other, other_meal["meal"]["id"])["calories"] == 10.0
    assert meal["meal"]["id"]


def test_nutrition_huge_numbers_and_restore_food_collision():
    user = make_user("nutrition-edge@example.com")
    for bad in (10**400, math.nan, math.inf, -math.inf):
        expect_error(lambda b=bad: n.validate_amount(b), "INVALID_INPUT", "amount")
        expect_error(
            lambda b=bad: n.validate_nutrient("calories", b),
            "INVALID_INPUT",
            "calories",
        )
    expect_error(
        lambda: n.create_food_item(user, "Huge", "g", calories=10**400),
        "INVALID_INPUT",
        "calories",
    )
    food = n.create_food_item(user, "Малая", "g", calories=100)
    expect_error(
        lambda: n.log_meal(
            user,
            {
                "date": "2026-12-01",
                "meal_type": "lunch",
                "items": [{"food_item": food["id"], "amount": 10**400}],
            },
        ),
        "INVALID_INPUT",
        "amount",
    )

    # Undoing a rename must fail cleanly if the old name was reused meanwhile.
    first = n.create_food_item(user, "Первый", "g", calories=100)
    second = n.create_food_item(user, "Второй", "g", calories=200)
    snapshot = n.food_item_snapshot(user, first["id"])
    n.update_food_item(user, first["id"], {"name": "Первый новый"})
    n.update_food_item(user, second["id"], {"name": "Первый"})
    expect_error(
        lambda: n.restore_food_item_snapshot(user, snapshot),
        "FOOD_ITEM_EXISTS",
    )
    assert FoodItem.objects.get(pk=first["id"]).name == "Первый новый"
    assert FoodItem.objects.get(pk=second["id"]).name == "Первый"


def test_sync_item_tombstone_stability_include_deleted_and_restore_food_ownership(
    monkeypatch,
):
    from apps.nutrition import sync as nutrition_sync

    user = make_user("nutrition-sync-edge@example.com")
    other = make_user("nutrition-sync-edge-other@example.com")
    food = n.create_food_item(user, "Гречка", "g", calories=343)
    meal = n.log_meal(
        user,
        {
            "date": "2026-12-03",
            "meal_type": "lunch",
            "items": [{"food_item": food["id"], "amount": 100}],
        },
    )
    meal_id = meal["meal"]["id"]
    item_id = meal["items"][0]["id"]

    # Repeated item tombstones keep the original deletedAt timestamp.
    clock = [0]

    def fake_now():
        clock[0] += 1
        return clock[0] * 1000

    monkeypatch.setattr(nutrition_sync, "now_ms", fake_now)
    n.apply_sync_nutrition(user, {"deletedMealItemIds": [item_id]})
    n.apply_sync_nutrition(user, {"deletedMealItemIds": [item_id]})
    item_row = MealItem.objects.get(pk=item_id)
    assert item_row.deleted_at == 1000

    # include_deleted=False hides meal tombstones but include_deleted=True keeps them.
    n.soft_delete_meal(user, meal_id)
    assert all(
        bundle["meal"]["id"] != meal_id
        for bundle in nutrition_sync.get_sync_state(user, include_deleted=False)["meals"]
    )
    assert any(
        bundle["meal"]["id"] == meal_id
        for bundle in nutrition_sync.get_sync_state(user, include_deleted=True)["meals"]
    )

    # Restoring a snapshot cannot attach another user's food item.
    active_meal = n.log_meal(
        user,
        {
            "date": "2026-12-04",
            "meal_type": "dinner",
            "items": [{"food_item": food["id"], "amount": 50}],
        },
    )
    snapshot = n.meal_snapshot(user, active_meal["meal"]["id"])
    foreign_food = n.create_food_item(other, "Чужая", "g", calories=50)
    snapshot["items"][0]["foodItemId"] = foreign_food["id"]
    expect_error(
        lambda: n.restore_meal_snapshot(user, snapshot),
        "FOOD_ITEM_ID_CONFLICT",
    )
    assert n.get_meal(user, active_meal["meal"]["id"])["items"][0]["foodItemId"] == food["id"]
