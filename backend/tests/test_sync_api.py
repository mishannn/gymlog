"""HTTP and adapter tests for GET/POST /api/sync on Django.

Covers the SPA sync contract from the Go backend: auth/audience/scopes,
payload limits, shape validation, atomic training+nutrition apply, LWW,
union, tombstones, food remapping/nutrients, legacy payloads and concurrency.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.db import connections
from django.test import Client, RequestFactory, override_settings

from apps.accounts.models import Approval, User
from apps.common.errors import AuthError, ToolError
from apps.nutrition import services as nutrition_services
from apps.oauth import services as oauth_services
from apps.sync_api import services as sync_services
from apps.sync_api import views as sync_views
from apps.training import services as training_services

pytestmark = pytest.mark.django_db

SMALL_DATASET = [
    {
        "id": "0025",
        "name": "barbell bench press",
        "name_ru": "Жим штанги лёжа",
        "category": "chest",
        "equipment": "barbell",
        "target": "pectorals",
        "muscle_group": "pectorals",
        "secondary_muscles": ["triceps", "delts"],
        "steps_ru": ["Лечь", "Жать"],
        "image": "images/0025.jpg",
        "gif": "videos/0025.gif",
        "attribution": "test",
    },
    {
        "id": "0100",
        "name": "dumbbell bench press",
        "name_ru": "Жим гантелей лёжа",
        "category": "chest",
        "equipment": "dumbbell",
        "target": "pectorals",
        "muscle_group": "pectorals",
        "secondary_muscles": ["triceps", "delts"],
        "steps_ru": ["Лечь", "Жать"],
        "image": "images/0100.jpg",
        "gif": "videos/0100.gif",
        "attribution": "test",
    },
]


@pytest.fixture
def seeded():
    training_services.seed_dataset(SMALL_DATASET)


def make_user(email: str, *, approved: bool = True) -> User:
    user = User.objects.create_user(
        email=email, password="password12345", name="Sync Tester"
    )
    if approved:
        Approval.objects.update_or_create(
            user=user,
            defaults={
                "status": Approval.Status.APPROVED,
                "requested_at": 0,
                "reviewed_at": 0,
            },
        )
    return user


def patch_auth(
    monkeypatch,
    user: User,
    scopes=("gymlog:read", "gymlog:write"),
    token: str = "test-token",
) -> str:
    """Install a deterministic verify_access_token for most HTTP tests."""

    def fake_verify(token_value, audience, required_scopes):
        assert audience == settings.PUBLIC_BASE_URL.rstrip("/") + "/api"
        if token_value == "bad-token":
            raise AuthError(
                401,
                "Invalid access token.",
                challenge='Bearer error="invalid_token"',
            )
        if token_value != token:
            raise AuthError(
                401,
                "Invalid access token.",
                challenge='Bearer error="invalid_token"',
            )
        missing = [
            scope for scope in (required_scopes or []) if scope not in scopes
        ]
        if missing:
            raise AuthError(
                403,
                "Missing required scope " + missing[0],
                challenge=(
                    'Bearer error="insufficient_scope", '
                    f'scope="{missing[0]}"'
                ),
            )
        return SimpleNamespace(user_id=user.id, scopes=list(scopes))

    monkeypatch.setattr(sync_services, "verify_access_token", fake_verify)
    return token


def auth_header(token: str = "test-token") -> dict[str, str]:
    return {"HTTP_AUTHORIZATION": "Bearer " + token}


def post_sync(client: Client, token: str, payload, **extra):
    data = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
    return client.post(
        "/api/sync",
        data=data,
        content_type="application/json",
        **auth_header(token),
        **extra,
    )


def get_sync(client: Client, token: str, **extra):
    return client.get("/api/sync", **auth_header(token), **extra)


def make_bundle(
    workout_id: str,
    *,
    date: str = "2026-11-29",
    note: str | None = "first",
    created: int = 10,
    updated: int = 10,
    entry_id: str | None = None,
    exercise_id: str = "ds-0025",
    sets: list[dict] | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
):
    workout = {
        "id": workout_id,
        "date": date,
        "createdAt": created,
        "updatedAt": updated,
    }
    if note is not None:
        workout["note"] = note
    if start_time is not None:
        workout["startTime"] = start_time
    if end_time is not None:
        workout["endTime"] = end_time
    if entry_id is None:
        entry_id = workout_id + "-entry"
    if sets is None:
        sets = [
            {
                "id": workout_id + "-set",
                "position": 1,
                "weight": 70,
                "reps": 5,
                "createdAt": created,
                "updatedAt": updated,
            }
        ]
    return {
        "workout": workout,
        "exercises": [
            {
                "id": entry_id,
                "exerciseId": exercise_id,
                "position": 1,
                "sets": sets,
            }
        ],
    }


def find_workout(state: dict, workout_id: str) -> dict | None:
    for bundle in state["workouts"]:
        if bundle["workout"]["id"] == workout_id:
            return bundle
    return None


def find_set(workout_bundle: dict, set_id: str) -> dict | None:
    for entry in workout_bundle["exercises"]:
        for item in entry["sets"]:
            if item["id"] == set_id:
                return item
    return None


def find_food(state: dict, food_id: str) -> dict | None:
    for item in state["foodItems"]:
        if item["id"] == food_id:
            return item
    return None


def find_food_by_name(state: dict, name: str) -> dict | None:
    for item in state["foodItems"]:
        if item["name"] == name:
            return item
    return None


def find_meal(state: dict, meal_id: str) -> dict | None:
    for bundle in state["meals"]:
        if bundle["meal"]["id"] == meal_id:
            return bundle
    return None


# ---------------------------------------------------------------------------
# Empty state, legacy payloads and partial nutrition updates
# ---------------------------------------------------------------------------


def test_empty_pull_push_and_combined_state_shape(monkeypatch):
    user = make_user("empty-sync@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    before_get = int(time.time() * 1000)
    response = get_sync(client, token)
    after_get = int(time.time() * 1000)
    assert response.status_code == 200, response.content
    assert response["Content-Type"].startswith("application/json")
    state = response.json()
    assert set(state) == {
        "workouts",
        "customExercises",
        "foodItems",
        "meals",
        "syncedAt",
    }
    assert state["workouts"] == []
    assert state["customExercises"] == []
    assert state["foodItems"] == []
    assert state["meals"] == []
    assert isinstance(state["syncedAt"], int) and not isinstance(
        state["syncedAt"], bool
    )
    assert before_get <= state["syncedAt"] <= after_get

    before_push = int(time.time() * 1000)
    response = post_sync(client, token, {"workouts": []})
    after_push = int(time.time() * 1000)
    assert response.status_code == 200, response.content
    pushed = response.json()
    assert set(pushed) == set(state)
    assert pushed["workouts"] == []
    assert pushed["customExercises"] == []
    assert pushed["foodItems"] == []
    assert pushed["meals"] == []
    assert before_push <= pushed["syncedAt"] <= after_push

    # Shape: workouts is required and must be an array.
    response = post_sync(client, token, {})
    assert response.status_code == 400
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "INVALID_INPUT"
    assert "workouts" in body["error"]["message"]


def test_combined_state_uses_one_shared_synced_at(monkeypatch):
    user = make_user("synced-at-sync@example.com")
    monkeypatch.setattr(
        training_services,
        "get_sync_state",
        lambda *args, **kwargs: {
            "workouts": [],
            "customExercises": [],
            "syncedAt": 111,
        },
    )
    monkeypatch.setattr(
        nutrition_services,
        "get_sync_state",
        lambda *args, **kwargs: {
            "foodItems": [],
            "meals": [],
            "syncedAt": 222,
        },
    )
    monkeypatch.setattr(sync_services, "now_ms", lambda: 333)
    state = sync_services.get_full_sync_state(user.id)
    assert state == {
        "workouts": [],
        "customExercises": [],
        "foodItems": [],
        "meals": [],
        "syncedAt": 333,
    }


def test_legacy_payload_without_nutrition_and_partial_updates(monkeypatch, seeded):
    user = make_user("legacy-sync@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    food_id = "11111111-2222-4333-8444-555555555551"
    meal_id = "11111111-2222-4333-8444-555555555553"
    item_id = "11111111-2222-4333-8444-555555555555"
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 100,
                    "protein": 10,
                    "fat": 2,
                    "carbs": 20,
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
                            "amount": 100,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 100,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content

    # Old clients send only the training fields; nutrition stays untouched.
    workout_id = "legacy-workout-1"
    response = post_sync(
        client,
        token,
        {
            "workouts": [make_bundle(workout_id, updated=10)],
            "deletedSetIds": [],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    assert find_workout(state, workout_id) is not None
    assert find_food(state, food_id)["calories"] == 100
    assert find_food(state, food_id)["protein"] == 10
    meal = find_meal(state, meal_id)
    assert meal is not None
    assert meal["meal"]["updatedAt"] == 100
    assert len(meal["items"]) == 1
    assert meal["items"][0]["id"] == item_id

    # Real domain services see the same data.
    assert training_services.get_workout(user.id, {"id": workout_id})["workout"]["id"] == workout_id
    assert nutrition_services.get_meal(user.id, meal_id)["meal"]["id"] == meal_id

    # Partial food update: omitted protein/carbs keep values, explicit null clears fat.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 999,
                    "fat": None,
                    "carbs": 30,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 200,
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    food = find_food(state, food_id)
    assert food["calories"] == 999
    assert food["protein"] == 10
    assert food["carbs"] == 30
    assert "fat" in food and food["fat"] is None
    assert find_meal(state, meal_id) is not None
    assert find_meal(state, meal_id)["meal"]["updatedAt"] == 100

    # Partial meal update: no foodItems, no deleted arrays; food and item stay.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-04",
                        "time": "18:00",
                        "mealType": "dinner",
                        "note": "changed",
                        "createdAt": 100,
                        "updatedAt": 300,
                    },
                    "items": [],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    assert find_food(state, food_id)["calories"] == 999
    meal = find_meal(state, meal_id)
    assert meal["meal"]["date"] == "2026-12-04"
    assert meal["meal"]["time"] == "18:00"
    assert meal["meal"]["mealType"] == "dinner"
    assert meal["meal"]["note"] == "sync\n\n---\n\nchanged"
    assert len(meal["items"]) == 1 and meal["items"][0]["id"] == item_id
    assert meal["calories"] == 999  # 100g of the updated 999 kcal food


# ---------------------------------------------------------------------------
# Union, LWW and every tombstone type
# ---------------------------------------------------------------------------


def test_union_lww_and_all_tombstones(monkeypatch, seeded):
    user = make_user("union-sync@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    wid1 = "aaaaaaaa-1111-4111-8111-111111111111"
    wid2 = "bbbbbbbb-2222-4222-8222-222222222222"
    s1 = wid1 + "-s1"
    s2 = wid1 + "-s2"
    s3 = wid2 + "-s3"
    custom_id = "custom-sync-1"
    food1 = "11111111-2222-4333-8444-555555555561"
    food2 = "11111111-2222-4333-8444-555555555562"
    meal1 = "11111111-2222-4333-8444-555555555563"
    meal2 = "11111111-2222-4333-8444-555555555564"
    item1 = "11111111-2222-4333-8444-555555555565"
    item2 = "11111111-2222-4333-8444-555555555566"

    # Device A pushes training + custom exercise + nutrition.
    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    note="first",
                    updated=10,
                    entry_id=wid1 + "-entry",
                    sets=[
                        {
                            "id": s1,
                            "position": 1,
                            "weight": 70,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 10,
                        },
                        {
                            "id": s2,
                            "position": 2,
                            "weight": 70,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 10,
                        },
                    ],
                )
            ],
            "customExercises": [
                {
                    "id": custom_id,
                    "name": "My Press",
                    "nameRu": "Мой жим",
                    "category": "chest",
                    "equipment": "barbell",
                    "target": "pectorals",
                    "muscleGroup": "chest",
                    "secondaryMuscles": ["triceps"],
                    "instructionStepsRu": ["step"],
                    "isActive": True,
                    "createdAt": 1,
                    "updatedAt": 1,
                }
            ],
            "foodItems": [
                {
                    "id": food1,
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
                        "id": meal1,
                        "date": "2026-12-03",
                        "time": "13:00",
                        "mealType": "lunch",
                        "note": "sync",
                        "createdAt": 100,
                        "updatedAt": 100,
                    },
                    "items": [
                        {
                            "id": item1,
                            "foodItemId": food1,
                            "position": 1,
                            "amount": 100,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 100,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content

    # Device B pulls, then adds its own offline workout/food/meal.
    pulled = get_sync(client, token).json()
    assert find_workout(pulled, wid1) is not None
    assert find_food(pulled, food1) is not None
    assert find_meal(pulled, meal1) is not None

    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid2,
                    date="2026-11-30",
                    updated=20,
                    entry_id=wid2 + "-entry",
                    sets=[
                        {
                            "id": s3,
                            "position": 1,
                            "weight": 40,
                            "reps": 8,
                            "createdAt": 20,
                            "updatedAt": 20,
                        }
                    ],
                )
            ],
            "foodItems": [
                {
                    "id": food2,
                    "name": "Рис",
                    "defaultUnit": "g",
                    "calories": 130,
                    "isActive": True,
                    "createdAt": 110,
                    "updatedAt": 110,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": meal2,
                        "date": "2026-12-03",
                        "mealType": "dinner",
                        "createdAt": 110,
                        "updatedAt": 110,
                    },
                    "items": [
                        {
                            "id": item2,
                            "foodItemId": food2,
                            "position": 1,
                            "amount": 100,
                            "unit": "g",
                            "createdAt": 110,
                            "updatedAt": 110,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    # Union: both devices' records are present.
    assert {item["workout"]["id"] for item in state["workouts"]} == {wid1, wid2}
    assert {item["id"] for item in state["foodItems"]} == {food1, food2}
    assert {item["meal"]["id"] for item in state["meals"]} == {meal1, meal2}
    assert any(item["id"] == custom_id for item in state["customExercises"])

    # Workout LWW: newer fields apply; stale fields are ignored; notes merge once.
    future = 9_000_000_000_000
    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    date="2026-11-24",
                    start_time="10:00",
                    end_time="11:00",
                    note="second",
                    created=10,
                    updated=future,
                )
            ]
        },
    )
    assert response.status_code == 200, response.content
    workout = find_workout(response.json(), wid1)["workout"]
    assert workout["date"] == "2026-11-24"
    assert workout["startTime"] == "10:00"
    assert workout["endTime"] == "11:00"
    assert workout["note"] == "first\n\n---\n\nsecond"

    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    date="2026-11-25",
                    created=10,
                    updated=5,
                    note=None,
                )
            ]
        },
    )
    assert response.status_code == 200, response.content
    assert find_workout(response.json(), wid1)["workout"]["date"] == "2026-11-24"

    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    date="2026-12-01",
                    start_time="10:00",
                    end_time="11:00",
                    note="second",
                    created=10,
                    updated=future + 1,
                )
            ]
        },
    )
    assert response.status_code == 200, response.content
    workout = find_workout(response.json(), wid1)["workout"]
    assert workout["date"] == "2026-12-01"
    assert workout["note"] == "first\n\n---\n\nsecond"

    # Set LWW: older update ignored, newer applied.
    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    date="2026-12-01",
                    start_time="10:00",
                    end_time="11:00",
                    created=10,
                    updated=future + 2,
                    sets=[
                        {
                            "id": s1,
                            "position": 1,
                            "weight": 99,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 5,
                        }
                    ],
                )
            ]
        },
    )
    assert response.status_code == 200, response.content
    assert find_set(find_workout(response.json(), wid1), s1)["weight"] == 70

    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    date="2026-12-01",
                    start_time="10:00",
                    end_time="11:00",
                    created=10,
                    updated=future + 3,
                    sets=[
                        {
                            "id": s1,
                            "position": 1,
                            "weight": 82.5,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 20,
                        }
                    ],
                )
            ]
        },
    )
    assert response.status_code == 200, response.content
    assert find_set(find_workout(response.json(), wid1), s1)["weight"] == 82.5

    # Set tombstone is stable and blocks stale updates.
    response = post_sync(client, token, {"workouts": [], "deletedSetIds": [s2]})
    assert response.status_code == 200, response.content
    deleted = find_set(find_workout(response.json(), wid1), s2)
    assert isinstance(deleted["deletedAt"], int)
    deleted_at = deleted["deletedAt"]
    response = post_sync(client, token, {"workouts": [], "deletedSetIds": [s2]})
    assert find_set(find_workout(response.json(), wid1), s2)["deletedAt"] == deleted_at
    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid1,
                    date="2026-12-01",
                    start_time="10:00",
                    end_time="11:00",
                    created=10,
                    updated=future + 4,
                    sets=[
                        {
                            "id": s2,
                            "position": 2,
                            "weight": 99,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 999,
                        }
                    ],
                )
            ]
        },
    )
    stale = find_set(find_workout(response.json(), wid1), s2)
    assert stale["deletedAt"] == deleted_at
    assert stale["weight"] == 70

    # Custom exercise deactivate tombstone.
    response = post_sync(
        client, token, {"workouts": [], "deletedExerciseIds": [custom_id]}
    )
    assert response.status_code == 200, response.content
    custom = next(
        item
        for item in response.json()["customExercises"]
        if item["id"] == custom_id
    )
    assert custom["isActive"] is False

    # Meal LWW + note merge once, stale ignored.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal1,
                        "date": "2026-12-05",
                        "time": "12:00",
                        "mealType": "dinner",
                        "note": "second",
                        "createdAt": 100,
                        "updatedAt": 200,
                    },
                    "items": [],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    meal = find_meal(response.json(), meal1)["meal"]
    assert meal["date"] == "2026-12-05"
    assert meal["time"] == "12:00"
    assert meal["mealType"] == "dinner"
    assert meal["note"] == "sync\n\n---\n\nsecond"
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal1,
                        "date": "2026-12-06",
                        "mealType": "lunch",
                        "note": "stale",
                        "createdAt": 100,
                        "updatedAt": 150,
                    },
                    "items": [],
                }
            ],
        },
    )
    stale_meal = find_meal(response.json(), meal1)["meal"]
    assert stale_meal["date"] == "2026-12-05"
    assert stale_meal["note"] == "sync\n\n---\n\nsecond"

    # Meal item tombstone is stable and blocks stale updates.
    response = post_sync(
        client, token, {"workouts": [], "deletedMealItemIds": [item1]}
    )
    assert response.status_code == 200, response.content
    item = find_meal(response.json(), meal1)["items"][0]
    assert isinstance(item["deletedAt"], int)
    item_deleted_at = item["deletedAt"]
    response = post_sync(
        client, token, {"workouts": [], "deletedMealItemIds": [item1]}
    )
    repeated_item_tombstone = find_meal(response.json(), meal1)["items"][0]
    # Go's SoftDeleteMealItemByID rewrites deleted_at on repeat, unlike sets/meals.
    assert isinstance(repeated_item_tombstone["deletedAt"], int)
    assert repeated_item_tombstone["deletedAt"] >= item_deleted_at
    item_deleted_at = repeated_item_tombstone["deletedAt"]
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal1,
                        "date": "2026-12-05",
                        "mealType": "dinner",
                        "createdAt": 100,
                        "updatedAt": 999,
                    },
                    "items": [
                        {
                            "id": item1,
                            "foodItemId": food1,
                            "position": 1,
                            "amount": 500,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 999,
                        }
                    ],
                }
            ],
        },
    )
    stale_item = find_meal(response.json(), meal1)["items"][0]
    assert stale_item["deletedAt"] == item_deleted_at
    assert stale_item["amount"] == 100

    # Meal tombstone is stable and blocks stale copies; domain lookup hides it.
    response = post_sync(
        client, token, {"workouts": [], "deletedMealIds": [meal1]}
    )
    assert response.status_code == 200, response.content
    deleted_meal = find_meal(response.json(), meal1)["meal"]
    meal_deleted_at = deleted_meal["deletedAt"]
    assert isinstance(meal_deleted_at, int)
    response = post_sync(
        client, token, {"workouts": [], "deletedMealIds": [meal1]}
    )
    assert find_meal(response.json(), meal1)["meal"]["deletedAt"] == meal_deleted_at
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal1,
                        "date": "2026-12-09",
                        "mealType": "lunch",
                        "createdAt": 100,
                        "updatedAt": 999999,
                    },
                    "items": [],
                }
            ],
        },
    )
    stale_deleted_meal = find_meal(response.json(), meal1)["meal"]
    assert stale_deleted_meal["deletedAt"] == meal_deleted_at
    assert stale_deleted_meal["date"] == "2026-12-05"
    with pytest.raises(ToolError) as exc:
        nutrition_services.get_meal(user.id, meal1)
    assert exc.value.code == "MEAL_NOT_FOUND"

    # Workout tombstone is stable and blocks stale copies; state keeps the row.
    response = post_sync(
        client, token, {"workouts": [], "deletedWorkoutIds": [wid2]}
    )
    assert response.status_code == 200, response.content
    deleted_workout = find_workout(response.json(), wid2)["workout"]
    workout_deleted_at = deleted_workout["deletedAt"]
    assert isinstance(workout_deleted_at, int)
    response = post_sync(
        client, token, {"workouts": [], "deletedWorkoutIds": [wid2]}
    )
    assert (
        find_workout(response.json(), wid2)["workout"]["deletedAt"]
        == workout_deleted_at
    )
    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    wid2,
                    date="2026-12-09",
                    created=20,
                    updated=future + 100,
                    entry_id=wid2 + "-entry",
                    sets=[],
                )
            ]
        },
    )
    stale_workout = find_workout(response.json(), wid2)["workout"]
    assert stale_workout["deletedAt"] == workout_deleted_at
    assert stale_workout["date"] == "2026-11-30"
    with pytest.raises(ToolError) as exc:
        training_services.get_workout(user.id, {"id": wid2})
    assert exc.value.code == "WORKOUT_NOT_FOUND"

    # Final GET still returns every tombstone/timestamp.
    final_state = get_sync(client, token).json()
    assert find_workout(final_state, wid2)["workout"]["deletedAt"] == workout_deleted_at
    assert find_set(find_workout(final_state, wid1), s2)["deletedAt"] == deleted_at
    assert find_meal(final_state, meal1)["meal"]["deletedAt"] == meal_deleted_at
    assert find_meal(final_state, meal1)["items"][0]["deletedAt"] == item_deleted_at
    assert (
        next(
            item
            for item in final_state["customExercises"]
            if item["id"] == custom_id
        )["isActive"]
        is False
    )


# ---------------------------------------------------------------------------
# Ownership conflicts roll back both domains
# ---------------------------------------------------------------------------


def test_foreign_id_conflicts_roll_back_both_domains(monkeypatch, seeded):
    owner = make_user("owner-sync@example.com")
    intruder = make_user("intruder-sync@example.com")

    wid = "owner-workout-1"
    set_id = "owner-set-1"
    custom_id = "owner-custom-1"
    food_id = "owner-food-1"
    meal_id = "owner-meal-1"
    item_id = "owner-item-1"
    assert sync_services.sync_all(
        owner.id,
        {
            "workouts": [
                make_bundle(
                    wid,
                    updated=10,
                    entry_id="owner-entry-1",
                    sets=[
                        {
                            "id": set_id,
                            "position": 1,
                            "weight": 60,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 10,
                        }
                    ],
                )
            ],
            "customExercises": [
                {
                    "id": custom_id,
                    "name": "Owner Press",
                    "nameRu": "Жим владельца",
                    "category": "chest",
                    "equipment": "barbell",
                    "target": "pectorals",
                    "muscleGroup": "chest",
                    "secondaryMuscles": [],
                    "instructionStepsRu": [],
                    "isActive": True,
                    "createdAt": 1,
                    "updatedAt": 1,
                }
            ],
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Овсянка",
                    "defaultUnit": "g",
                    "calories": 370,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 100,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-04",
                        "mealType": "breakfast",
                        "createdAt": 100,
                        "updatedAt": 100,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 50,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 100,
                        }
                    ],
                }
            ],
        },
    )

    token = patch_auth(monkeypatch, intruder)
    client = Client()

    def assert_intruder_state_empty():
        state = get_sync(client, token).json()
        assert state["workouts"] == []
        assert state["customExercises"] == []
        assert state["foodItems"] == []
        assert state["meals"] == []

    def intruder_payload(case: str):
        new_wid = f"intruder-workout-{case}"
        new_food = f"intruder-food-{case}"
        new_meal = f"intruder-meal-{case}"
        new_item = f"intruder-item-{case}"
        return {
            "workouts": [
                make_bundle(new_wid, updated=10, entry_id=f"intruder-entry-{case}")
            ],
            "foodItems": [
                {
                    "id": new_food,
                    "name": f"Еда {case}",
                    "defaultUnit": "g",
                    "calories": 100,
                    "isActive": True,
                    "createdAt": 1,
                    "updatedAt": 1,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": new_meal,
                        "date": "2026-12-04",
                        "mealType": "lunch",
                        "createdAt": 1,
                        "updatedAt": 1,
                    },
                    "items": [
                        {
                            "id": new_item,
                            "foodItemId": new_food,
                            "position": 1,
                            "amount": 10,
                            "unit": "g",
                            "createdAt": 1,
                            "updatedAt": 1,
                        }
                    ],
                }
            ],
        }

    # Foreign workout upsert + new food: rejected; nothing from intruder stored.
    payload = intruder_payload("workout")
    payload["workouts"].append(
        make_bundle(wid, updated=1, entry_id="intruder-entry-conflict", sets=[])
    )
    response = post_sync(client, token, payload)
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "WORKOUT_ID_CONFLICT"
    assert response.json()["error"].get("hint")
    assert_intruder_state_empty()

    # Foreign workout/set/meal tombstones all reject with 409.
    for case, body, code in [
        ("del-workout", {"deletedWorkoutIds": [wid]}, "WORKOUT_ID_CONFLICT"),
        ("del-set", {"deletedSetIds": [set_id]}, "SET_ID_CONFLICT"),
        ("del-meal", {"deletedMealIds": [meal_id]}, "MEAL_ID_CONFLICT"),
        ("del-item", {"deletedMealItemIds": [item_id]}, "MEAL_ITEM_ID_CONFLICT"),
    ]:
        payload = intruder_payload(case)
        payload.update(body)
        response = post_sync(client, token, payload)
        assert response.status_code == 409, (case, response.content)
        assert response.json()["error"]["code"] == code
        assert_intruder_state_empty()

    # Foreign meal upsert after training writes: outer transaction rolls back training too.
    payload = intruder_payload("meal-upsert")
    payload["meals"][0]["meal"]["id"] = meal_id
    response = post_sync(client, token, payload)
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "MEAL_ID_CONFLICT"
    assert_intruder_state_empty()

    # Foreign food id after training writes: rollback both training and nutrition.
    payload = intruder_payload("food-upsert")
    payload["foodItems"].append(
        {
            "id": food_id,
            "name": "Захват",
            "defaultUnit": "g",
            "isActive": True,
            "createdAt": 1,
            "updatedAt": 999,
        }
    )
    response = post_sync(client, token, payload)
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "FOOD_ITEM_ID_CONFLICT"
    assert_intruder_state_empty()

    # Referencing another user's food in a meal is also a 409 and rolls back.
    payload = intruder_payload("food-ref")
    payload["meals"][0]["items"][0]["foodItemId"] = food_id
    response = post_sync(client, token, payload)
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "FOOD_ITEM_ID_CONFLICT"
    assert_intruder_state_empty()

    # Owner's data is untouched.
    owner_state = get_sync(client, token).json()  # intruder's state
    assert owner_state["workouts"] == []
    owner_real_state = sync_services.get_full_sync_state(owner.id)
    assert find_workout(owner_real_state, wid)["workout"]["deletedAt"] is None
    assert find_set(find_workout(owner_real_state, wid), set_id)["deletedAt"] is None
    assert find_food(owner_real_state, food_id)["isActive"] is True
    assert find_meal(owner_real_state, meal_id)["meal"]["deletedAt"] is None


# ---------------------------------------------------------------------------
# Nutrition: duplicate food remap, MCP food, nutrients, deleted product history
# ---------------------------------------------------------------------------


def test_food_duplicate_remap_mcp_food_nutrients_and_deleted_history(
    monkeypatch,
):
    user = make_user("nutrition-sync@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    # Food created via MCP domain service is visible to sync and usable by a
    # meal without resending the food item.
    mcp_food = nutrition_services.create_food_item(
        user, "Овсянка", "g", calories=370, protein=13, fat=7, carbs=60
    )
    mcp_food_id = mcp_food["id"]
    meal_id = "22222222-3333-4444-8555-666666666661"
    item_id = "22222222-3333-4444-8555-666666666662"
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-04",
                        "mealType": "breakfast",
                        "createdAt": 200,
                        "updatedAt": 200,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": mcp_food_id,
                            "position": 1,
                            "amount": 50,
                            "unit": "g",
                            "createdAt": 200,
                            "updatedAt": 200,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    assert find_food(state, mcp_food_id)["calories"] == 370
    bundle = find_meal(state, meal_id)
    assert bundle["calories"] == 185.0
    assert bundle["protein"] == 6.5
    assert bundle["fat"] == 3.5
    assert bundle["carbs"] == 30.0
    assert bundle["items"][0]["foodItemId"] == mcp_food_id

    # Updating the meal still does not require resending the food item.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-04",
                        "mealType": "breakfast",
                        "note": "updated",
                        "createdAt": 200,
                        "updatedAt": 300,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": mcp_food_id,
                            "position": 1,
                            "amount": 80,
                            "unit": "g",
                            "createdAt": 200,
                            "updatedAt": 300,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    assert find_meal(response.json(), meal_id)["calories"] == 296.0

    # Duplicate normalized name from another device remaps meal references.
    canonical_id = "11111111-2222-4333-8444-555555555551"
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": canonical_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 343,
                    "protein": 13,
                    "fat": 2,
                    "carbs": 71.6,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 100,
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    alias_food_id = "11111111-2222-4333-8444-555555555552"
    alias_meal_id = "11111111-2222-4333-8444-555555555554"
    alias_item_id = "11111111-2222-4333-8444-555555555556"
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": alias_food_id,
                    "name": "  гречка ",
                    "defaultUnit": "g",
                    "calories": 343,
                    "protein": 13,
                    "fat": 2,
                    "carbs": 71.6,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 100,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": alias_meal_id,
                        "date": "2026-12-03",
                        "mealType": "dinner",
                        "createdAt": 100,
                        "updatedAt": 100,
                    },
                    "items": [
                        {
                            "id": alias_item_id,
                            "foodItemId": alias_food_id,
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
    assert response.status_code == 200, response.content
    state = response.json()
    assert find_food(state, alias_food_id) is None
    canonical_after = find_food(state, canonical_id)
    assert canonical_after is not None
    assert canonical_after["normalizedName"] == "гречка"
    assert canonical_after["calories"] == 343
    alias_bundle = find_meal(state, alias_meal_id)
    assert alias_bundle["items"][0]["foodItemId"] == canonical_id
    assert alias_bundle["calories"] == 617.4
    assert len(state["foodItems"]) == 2

    # Nutrients: omitted keeps, explicit null clears, stale update ignored.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": canonical_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 999,
                    "fat": None,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 120,
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    food = find_food(state, canonical_id)
    assert food["calories"] == 999
    assert food["protein"] == 13
    assert food["carbs"] == 71.6
    assert "fat" in food and food["fat"] is None
    assert food["updatedAt"] == 120

    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": canonical_id,
                    "name": "Старое имя",
                    "defaultUnit": "g",
                    "calories": 1,
                    "fat": 5,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 110,
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    food = find_food(response.json(), canonical_id)
    assert food["name"] == "Гречка"
    assert food["calories"] == 999
    assert food["fat"] is None
    assert food["updatedAt"] == 120

    # Product tombstone keeps history in meals and sync state, hides from search.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": canonical_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 999,
                    "fat": None,
                    "isActive": False,
                    "createdAt": 100,
                    "updatedAt": 130,
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    dead_food = find_food(state, canonical_id)
    assert dead_food is not None
    assert dead_food["isActive"] is False
    assert dead_food["updatedAt"] == 130
    history_bundle = find_meal(state, alias_meal_id)
    assert history_bundle["items"][0]["foodItemId"] == canonical_id
    assert history_bundle["items"][0]["foodItem"]["name"] == "Гречка"
    assert history_bundle["items"][0]["calories"] == 1798.2
    assert all(
        item["id"] != canonical_id
        for item in nutrition_services.search_food_items(user, "гречка")
    )
    with pytest.raises(ToolError):
        nutrition_services.resolve_food_item(user, canonical_id)

    # Stale client cannot resurrect the deleted product.
    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "foodItems": [
                {
                    "id": canonical_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 999,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 120,
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    assert find_food(response.json(), canonical_id)["isActive"] is False


def test_unknown_and_foreign_meal_food_references(monkeypatch):
    owner = make_user("food-owner@example.com")
    other = make_user("food-other@example.com")
    foreign_food = nutrition_services.create_food_item(owner, "Чужая овсянка", "g")
    token = patch_auth(monkeypatch, other)
    client = Client()

    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": "unknown-meal-1",
                        "date": "2026-12-04",
                        "mealType": "snack",
                        "createdAt": 1,
                        "updatedAt": 1,
                    },
                    "items": [
                        {
                            "id": "unknown-item-1",
                            "foodItemId": "missing-food-id",
                            "position": 1,
                            "amount": 10,
                            "unit": "g",
                            "createdAt": 1,
                            "updatedAt": 1,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 400, response.content
    body = response.json()
    assert body["error"]["code"] == "INVALID_INPUT"
    assert "Unknown food item" in body["error"]["message"]

    response = post_sync(
        client,
        token,
        {
            "workouts": [],
            "meals": [
                {
                    "meal": {
                        "id": "foreign-meal-1",
                        "date": "2026-12-04",
                        "mealType": "snack",
                        "createdAt": 1,
                        "updatedAt": 1,
                    },
                    "items": [
                        {
                            "id": "foreign-item-1",
                            "foodItemId": foreign_food["id"],
                            "position": 1,
                            "amount": 10,
                            "unit": "g",
                            "createdAt": 1,
                            "updatedAt": 1,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 409, response.content
    assert response.json()["error"]["code"] == "FOOD_ITEM_ID_CONFLICT"
    assert get_sync(client, token).json()["meals"] == []


# ---------------------------------------------------------------------------
# HTTP errors, auth, payload limit
# ---------------------------------------------------------------------------


def test_auth_bearer_errors_scopes_cookies_and_methods(monkeypatch):
    user = make_user("auth-sync@example.com")
    token = patch_auth(
        monkeypatch,
        user,
        scopes=("gymlog:read", "gymlog:write"),
    )
    client = Client()

    response = client.get("/api/sync")
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"
    assert response.json() == {
        "ok": False,
        "error": {
            "code": "UNAUTHORIZED",
            "message": "Bearer access token required.",
        },
    }

    response = client.get("/api/sync", HTTP_AUTHORIZATION="Bearer    ")
    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["message"] == "Empty access token."

    response = get_sync(client, "bad-token")
    assert response.status_code == 401
    assert "Bearer" in response["WWW-Authenticate"]
    assert response.json()["error"]["code"] == "UNAUTHORIZED"

    # Cookies alone never authenticate the bearer API.
    response = client.get(
        "/api/sync", HTTP_COOKIE="session_token=some-session-cookie"
    )
    assert response.status_code == 401

    response = client.put(
        "/api/sync", data="{}", content_type="application/json", **auth_header(token)
    )
    assert response.status_code == 405
    assert response.json() == {
        "ok": False,
        "error": {"code": "NOT_FOUND", "message": "Method Not Allowed"},
    }

    # Read scope can GET but cannot POST.
    patch_auth(monkeypatch, user, scopes=("gymlog:read",))
    assert get_sync(client, token).status_code == 200
    response = post_sync(client, token, {"workouts": []})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    assert "gymlog:write" in response.json()["error"]["message"]
    assert "insufficient_scope" in response["WWW-Authenticate"]

    # Write scope cannot GET.
    patch_auth(monkeypatch, user, scopes=("gymlog:write",))
    response = get_sync(client, token)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    assert "gymlog:read" in response.json()["error"]["message"]


def test_invalid_json_shape_validation_and_payload_limits(monkeypatch, seeded):
    user = make_user("errors-sync@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    response = post_sync(client, token, "{")
    assert response.status_code == 400
    assert response.json() == {
        "ok": False,
        "error": {"code": "INVALID_INPUT", "message": "Invalid JSON."},
    }
    for raw in ("[]", "null", "42", '"text"'):
        response = post_sync(client, token, raw)
        assert response.status_code == 400, raw
        assert response.json() == {
            "ok": False,
            "error": {"code": "INVALID_INPUT", "message": "Invalid JSON body."},
        }

    # NaN/Infinity are invalid JSON for Go's parser as well.
    for raw in ('{"workouts": [], "foodItems": [{"id": "x", "calories": NaN}]}',):
        response = post_sync(client, token, raw)
        assert response.status_code == 400
        assert response.json()["error"]["message"] == "Invalid JSON."

    cases = [
        ({}, "workouts must be an array"),
        ({"workouts": {}}, "workouts must be an array"),
        ({"workouts": ["bad"]}, "Invalid workout bundle."),
        ({"workouts": [{"exercises": {}}]}, "exercises must be an array"),
        (
            {"workouts": [{"exercises": [{"sets": {}}]}]},
            "sets must be an array",
        ),
        ({"workouts": [], "customExercises": "nope"}, "customExercises"),
        ({"workouts": [], "foodItems": {}}, "foodItems"),
        ({"workouts": [], "meals": "nope"}, "meals"),
        ({"workouts": [], "meals": ["bad"]}, "Invalid meal bundle."),
        (
            {"workouts": [], "meals": [{"meal": {}, "items": {}}]},
            "meal items must be an array",
        ),
        ({"workouts": [], "deletedMealIds": [""]}, "deletedMealIds"),
        ({"workouts": [], "deletedSetIds": "x"}, "deletedSetIds"),
        ({"workouts": [], "deletedWorkoutIds": ["x" * 201]}, "deletedWorkoutIds"),
    ]
    for payload, contains in cases:
        response = post_sync(client, token, payload)
        assert response.status_code == 400, (payload, response.content)
        body = response.json()
        assert body["ok"] is False
        assert body["error"]["code"] == "INVALID_INPUT"
        assert contains in body["error"]["message"], (payload, body)

    # Invalid shape is rejected before the transaction: no partial training write.
    response = post_sync(
        client,
        token,
        {
            "workouts": [make_bundle("must-not-exist", updated=10)],
            "foodItems": "not-an-array",
        },
    )
    assert response.status_code == 400
    assert get_sync(client, token).json()["workouts"] == []

    # Payload limit from the actual body.
    with override_settings(MAX_SYNC_PAYLOAD_BYTES=64):
        response = post_sync(
            client,
            token,
            {"workouts": [make_bundle("too-large-payload", updated=10)]},
        )
        assert response.status_code == 413
        assert response.json() == {
            "ok": False,
            "error": {
                "code": "PAYLOAD_TOO_LARGE",
                "message": "Maximum 8 MB.",
            },
        }

        # Oversized Content-Length is rejected before authentication.
        factory = RequestFactory()
        request = factory.post(
            "/api/sync", data=b"{}", content_type="application/json"
        )
        request.META["CONTENT_LENGTH"] = "1000"
        response = sync_views.sync_view(request)
        assert response.status_code == 413
        assert json.loads(response.content)["error"]["code"] == "PAYLOAD_TOO_LARGE"

        # Actual body limit also applies when Content-Length is missing/empty.
        request = factory.post(
            "/api/sync",
            data=json.dumps({"workouts": [make_bundle("too-large-no-length")]}),
            content_type="application/json",
        )
        request.META["CONTENT_LENGTH"] = ""
        request.META["HTTP_AUTHORIZATION"] = "Bearer " + token
        response = sync_views.sync_view(request)
        assert response.status_code == 413
        assert json.loads(response.content)["error"]["code"] == "PAYLOAD_TOO_LARGE"

    # Nothing oversized was applied.
    state = get_sync(client, token).json()
    assert state["workouts"] == []


def test_unhandled_service_error_returns_500_json(monkeypatch):
    user = make_user("boom-sync@example.com")
    token = patch_auth(monkeypatch, user)

    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(sync_services, "get_full_sync_state", boom)
    response = get_sync(Client(), token)
    assert response.status_code == 500
    assert response.json() == {
        "ok": False,
        "error": {"code": "INTERNAL", "message": "Internal server error."},
    }


# ---------------------------------------------------------------------------
# Real OAuth token verification (JWT audience/scopes/revocation)
# ---------------------------------------------------------------------------


def test_real_oauth_access_token_audience_scopes_and_revocation():
    user = make_user("real-token-sync@example.com", approved=True)
    oauth_services.provision_clients(settings.PUBLIC_BASE_URL)
    audience = settings.PUBLIC_BASE_URL.rstrip("/") + "/api"
    client = Client()

    rw_token = oauth_services.create_access_token(
        user,
        "gymlog-spa",
        ["gymlog:read", "gymlog:write"],
        audience,
    )
    read_token = oauth_services.create_access_token(
        user, "gymlog-spa", ["gymlog:read"], audience
    )
    wrong_audience_token = oauth_services.create_access_token(
        user,
        "gymlog-spa",
        ["gymlog:read", "gymlog:write"],
        settings.PUBLIC_BASE_URL.rstrip("/") + "/mcp",
    )

    response = get_sync(client, rw_token)
    assert response.status_code == 200, response.content
    response = post_sync(client, rw_token, {"workouts": []})
    assert response.status_code == 200, response.content

    response = get_sync(client, read_token)
    assert response.status_code == 200, response.content
    response = post_sync(client, read_token, {"workouts": []})
    assert response.status_code == 403, response.content
    assert response.json()["error"]["code"] == "FORBIDDEN"
    assert "insufficient_scope" in response["WWW-Authenticate"]

    response = get_sync(client, wrong_audience_token)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert "Bearer" in response["WWW-Authenticate"]

    oauth_services.revoke_access_token(rw_token)
    response = get_sync(client, rw_token)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_concurrent_sync_same_user_serializes(monkeypatch, seeded):
    user = make_user("concurrent-sync@example.com")
    token = patch_auth(monkeypatch, user)
    barrier = threading.Barrier(2)

    def worker(index: int):
        try:
            connections.close_all()
            wid = f"concurrent-workout-{index}"
            client = Client()
            barrier.wait(timeout=10)
            response = post_sync(
                client,
                token,
                {
                    "workouts": [
                        make_bundle(
                            wid,
                            date=f"2026-12-0{index}",
                            updated=100 + index,
                            entry_id=f"concurrent-entry-{index}",
                            sets=[
                                {
                                    "id": f"concurrent-set-{index}",
                                    "position": 1,
                                    "weight": 50 + index,
                                    "reps": 5,
                                    "createdAt": 100 + index,
                                    "updatedAt": 100 + index,
                                }
                            ],
                        )
                    ]
                },
            )
            return response.status_code, response.json()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(worker, 1)
        second = pool.submit(worker, 2)
        r1 = first.result(timeout=30)
        r2 = second.result(timeout=30)

    assert r1[0] == 200, r1
    assert r2[0] == 200, r2
    state = get_sync(Client(), token).json()
    ids = {bundle["workout"]["id"] for bundle in state["workouts"]}
    assert ids == {"concurrent-workout-1", "concurrent-workout-2"}


def test_sync_rejects_deep_json_and_bad_numeric_payloads(monkeypatch, seeded):
    user = make_user("edge-sync@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    # Too deeply nested structures are rejected with a 400 JSON error, not a 500.
    nested = "[" * 80 + "0" + "]" * 80
    response = post_sync(
        client, token, '{"workouts": [], "customExercises": ' + nested + "}"
    )
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "INVALID_INPUT"
    very_deep = "[" * 2000 + "0" + "]" * 2000
    response = post_sync(
        client, token, '{"workouts": [], "customExercises": ' + very_deep + "}"
    )
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "INVALID_INPUT"

    # Huge integers and fractional reps are validation errors, not 500s/truncation.
    huge = make_bundle(
        "huge-weight-workout",
        updated=10,
        entry_id="huge-entry",
        sets=[
            {
                "id": "huge-set",
                "position": 1,
                "weight": 10**400,
                "reps": 5,
                "createdAt": 10,
                "updatedAt": 10,
            }
        ],
    )
    response = post_sync(client, token, {"workouts": [huge]})
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "INVALID_INPUT"

    fractional = make_bundle(
        "fractional-reps-workout",
        updated=10,
        entry_id="fractional-entry",
        sets=[
            {
                "id": "fractional-set",
                "position": 1,
                "weight": 50,
                "reps": 5.5,
                "createdAt": 10,
                "updatedAt": 10,
            }
        ],
    )
    response = post_sync(client, token, {"workouts": [fractional]})
    assert response.status_code == 400, response.content
    assert response.json()["error"]["code"] == "INVALID_INPUT"

    state = get_sync(client, token).json()
    assert state["workouts"] == []


def test_sync_rejects_foreign_custom_exercise_reference(monkeypatch, seeded):
    owner = make_user("exercise-owner@example.com")
    intruder = make_user("exercise-intruder@example.com")
    custom = training_services.create_custom_exercise(
        owner.id,
        {"name": "Private Press", "muscleGroup": "chest", "equipment": "barbell"},
    )
    token = patch_auth(monkeypatch, intruder)
    client = Client()

    response = post_sync(
        client,
        token,
        {
            "workouts": [
                make_bundle(
                    "intruder-workout",
                    updated=10,
                    entry_id="intruder-entry",
                    exercise_id=custom["id"],
                    sets=[
                        {
                            "id": "intruder-set",
                            "position": 1,
                            "weight": 40,
                            "reps": 5,
                            "createdAt": 10,
                            "updatedAt": 10,
                        }
                    ],
                )
            ]
        },
    )
    assert response.status_code == 400, response.content
    body = response.json()
    assert body["error"]["code"] == "INVALID_INPUT"
    assert "Unknown exercises" in body["error"]["message"]
    assert get_sync(client, token).json()["workouts"] == []
    assert training_services.Exercise.objects.get(id=custom["id"]).owner_id == owner.id


# ---------------------------------------------------------------------------
# Diary snapshots (workout exercise / meal item)
# ---------------------------------------------------------------------------


def test_sync_snapshot_roundtrip_and_catalog_rename_keeps_stored_values(
    monkeypatch, seeded
):
    user = make_user("snapshot-roundtrip@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    workout_id = "snapshot-workout-1"
    entry_id = "snapshot-entry-1"
    food_id = "22222222-3333-4444-8555-666666666671"
    meal_id = "22222222-3333-4444-8555-666666666672"
    item_id = "22222222-3333-4444-8555-666666666673"

    exercise_snapshot = {
        "id": "ds-0025",
        "name": "Client bench press",
        "nameRu": "Клиентский жим",
        "aliasRu": "жим",
        "category": "chest",
        "equipment": "barbell",
        "target": "pectorals",
        "muscleGroup": "pectorals",
        "secondaryMuscles": ["triceps"],
        "searchText": "client bench press",
    }
    food_snapshot = {
        "id": food_id,
        "name": "Клиентская гречка",
        "normalizedName": "клиентская гречка",
        "defaultUnit": "g",
        "calories": 123,
        "protein": 4.5,
        "fat": 1.5,
        "carbs": 25,
    }

    bundle = make_bundle(workout_id, updated=10, entry_id=entry_id)
    bundle["exercises"][0]["exerciseSnapshot"] = exercise_snapshot
    response = post_sync(
        client,
        token,
        {
            "workouts": [bundle],
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Гречка",
                    "defaultUnit": "g",
                    "calories": 343,
                    "protein": 13,
                    "fat": 2,
                    "carbs": 71.6,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 100,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-05",
                        "mealType": "lunch",
                        "createdAt": 100,
                        "updatedAt": 100,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 100,
                            "unit": "g",
                            "foodSnapshot": food_snapshot,
                            "createdAt": 100,
                            "updatedAt": 100,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    entry = find_workout(state, workout_id)["exercises"][0]
    assert entry["exerciseSnapshot"] == exercise_snapshot
    assert entry["exercise"]["id"] == "ds-0025"
    item = find_meal(state, meal_id)["items"][0]
    assert item["foodSnapshot"] == food_snapshot
    assert item["foodItem"]["name"] == "Гречка"

    pulled = get_sync(client, token).json()
    assert (
        find_workout(pulled, workout_id)["exercises"][0]["exerciseSnapshot"]
        == exercise_snapshot
    )
    assert find_meal(pulled, meal_id)["items"][0]["foodSnapshot"] == food_snapshot

    # Domain/MCP serialization exposes the same snapshots.
    domain_workout = training_services.get_workout(user.id, {"id": workout_id})
    assert domain_workout["exercises"][0]["exerciseSnapshot"] == exercise_snapshot
    domain_meal = nutrition_services.get_meal(user.id, meal_id)
    assert domain_meal["items"][0]["foodSnapshot"] == food_snapshot
    logged_meal = nutrition_services.log_meal(
        user,
        {
            "date": "2026-12-06",
            "meal_type": "snack",
            "items": [{"food_item": food_id, "amount": 50}],
        },
    )
    assert logged_meal["items"][0]["foodSnapshot"]["id"] == food_id

    # Old clients omitting snapshots must not clear stored snapshots.
    response = post_sync(
        client,
        token,
        {
            "workouts": [make_bundle(workout_id, updated=11, entry_id=entry_id)],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-05",
                        "mealType": "dinner",
                        "createdAt": 100,
                        "updatedAt": 200,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 100,
                            "unit": "g",
                            "createdAt": 100,
                            "updatedAt": 200,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    assert (
        find_workout(state, workout_id)["exercises"][0]["exerciseSnapshot"]
        == exercise_snapshot
    )
    assert find_meal(state, meal_id)["items"][0]["foodSnapshot"] == food_snapshot

    # Explicitly provided snapshots on update replace old stored snapshots.
    updated_exercise_snapshot = {
        **exercise_snapshot,
        "name": "Updated bench press",
        "searchText": "updated bench press",
    }
    updated_food_snapshot = {
        **food_snapshot,
        "name": "Обновлённая гречка",
        "calories": 150,
    }
    bundle = make_bundle(workout_id, updated=12, entry_id=entry_id)
    bundle["exercises"][0]["exerciseSnapshot"] = updated_exercise_snapshot
    response = post_sync(
        client,
        token,
        {
            "workouts": [bundle],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-05",
                        "mealType": "dinner",
                        "createdAt": 100,
                        "updatedAt": 250,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 100,
                            "unit": "g",
                            "foodSnapshot": updated_food_snapshot,
                            "createdAt": 100,
                            "updatedAt": 250,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    assert (
        find_workout(state, workout_id)["exercises"][0]["exerciseSnapshot"]
        == updated_exercise_snapshot
    )
    assert (
        find_meal(state, meal_id)["items"][0]["foodSnapshot"]
        == updated_food_snapshot
    )
    exercise_snapshot = updated_exercise_snapshot
    food_snapshot = updated_food_snapshot

    # Renaming catalog rows must not mutate stored snapshots.
    training_services.Exercise.objects.filter(id="ds-0025").update(
        name_en="Renamed bench press", name_ru="Переименованный жим"
    )
    nutrition_services.update_food_item(
        user, food_id, {"name": "Гречка новая", "calories": 999}
    )
    pulled = get_sync(client, token).json()
    entry = find_workout(pulled, workout_id)["exercises"][0]
    assert entry["exerciseSnapshot"] == exercise_snapshot
    assert entry["exercise"]["name_en"] == "Renamed bench press"
    item = find_meal(pulled, meal_id)["items"][0]
    assert item["foodSnapshot"] == food_snapshot
    assert item["foodItem"]["name"] == "Гречка новая"


def test_sync_old_client_gets_server_derived_snapshots_and_null_fallback(
    monkeypatch, seeded
):
    user = make_user("snapshot-derived@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    workout_id = "derived-workout-1"
    entry_id = "derived-entry-1"
    food_id = "33333333-4444-4555-8666-777777777771"
    meal_id = "33333333-4444-4555-8666-777777777772"
    item_id = "33333333-4444-4555-8666-777777777773"

    # Omit exerciseSnapshot and pass foodSnapshot explicitly as null.
    response = post_sync(
        client,
        token,
        {
            "workouts": [make_bundle(workout_id, updated=10, entry_id=entry_id)],
            "foodItems": [
                {
                    "id": food_id,
                    "name": "Овсянка",
                    "defaultUnit": "g",
                    "calories": 370,
                    "protein": 13,
                    "fat": 7,
                    "carbs": 60,
                    "isActive": True,
                    "createdAt": 100,
                    "updatedAt": 100,
                }
            ],
            "meals": [
                {
                    "meal": {
                        "id": meal_id,
                        "date": "2026-12-05",
                        "mealType": "breakfast",
                        "createdAt": 100,
                        "updatedAt": 100,
                    },
                    "items": [
                        {
                            "id": item_id,
                            "foodItemId": food_id,
                            "position": 1,
                            "amount": 100,
                            "unit": "g",
                            "foodSnapshot": None,
                            "createdAt": 100,
                            "updatedAt": 100,
                        }
                    ],
                }
            ],
        },
    )
    assert response.status_code == 200, response.content
    state = response.json()
    entry = find_workout(state, workout_id)["exercises"][0]
    derived_exercise = entry["exerciseSnapshot"]
    assert derived_exercise["id"] == "ds-0025"
    assert derived_exercise["name"] == "barbell bench press"
    assert derived_exercise["nameRu"] == "Жим штанги лёжа"
    assert derived_exercise["category"] == "chest"
    assert derived_exercise["equipment"] == "barbell"
    assert derived_exercise["target"] == "pectorals"
    assert (
        derived_exercise["muscleGroup"]
        == entry["exercise"]["primary_muscle_group"]["id"]
    )
    assert derived_exercise["secondaryMuscles"] == [
        group["id"] for group in entry["exercise"]["secondary_muscle_groups"]
    ]
    assert "barbell bench press" in derived_exercise["searchText"]
    assert entry["exercise"]["id"] == "ds-0025"

    item = find_meal(state, meal_id)["items"][0]
    derived_food = item["foodSnapshot"]
    assert derived_food == {
        "id": food_id,
        "name": "Овсянка",
        "normalizedName": "овсянка",
        "defaultUnit": "g",
        "calories": 370.0,
        "protein": 13.0,
        "fat": 7.0,
        "carbs": 60.0,
    }
    assert item["foodItem"]["name"] == "Овсянка"

    # Derived snapshots are persisted for new sync rows.
    stored_entry = training_services.WorkoutExercise.objects.get(pk=entry_id)
    assert stored_entry.snapshot == derived_exercise
    stored_item = nutrition_services.MealItem.objects.get(pk=item_id)
    assert stored_item.snapshot == derived_food

    # Rows whose snapshot is still null fall back to the current catalog on GET.
    training_services.WorkoutExercise.objects.filter(pk=entry_id).update(snapshot=None)
    nutrition_services.MealItem.objects.filter(pk=item_id).update(snapshot=None)
    training_services.Exercise.objects.filter(id="ds-0025").update(
        name_en="Renamed bench", name_ru="Новый жим"
    )
    nutrition_services.update_food_item(
        user, food_id, {"name": "Овсянка новая", "calories": 380}
    )
    pulled = get_sync(client, token).json()
    fallback_entry = find_workout(pulled, workout_id)["exercises"][0]
    assert fallback_entry["exerciseSnapshot"]["name"] == "Renamed bench"
    assert fallback_entry["exerciseSnapshot"]["nameRu"] == "Новый жим"
    fallback_item = find_meal(pulled, meal_id)["items"][0]
    assert fallback_item["foodSnapshot"]["name"] == "Овсянка новая"
    assert fallback_item["foodSnapshot"]["calories"] == 380.0


def test_sync_rejects_invalid_snapshot_types(monkeypatch, seeded):
    user = make_user("snapshot-invalid@example.com")
    token = patch_auth(monkeypatch, user)
    client = Client()

    for bad in ("bad", 123, ["id"], True):
        bundle = make_bundle("invalid-snapshot-workout", updated=10)
        bundle["exercises"][0]["exerciseSnapshot"] = bad
        response = post_sync(
            client,
            token,
            {"workouts": [bundle]},
        )
        assert response.status_code == 400, (bad, response.content)
        body = response.json()
        assert body["error"]["code"] == "INVALID_INPUT"
        assert "exerciseSnapshot" in body["error"]["message"]

        response = post_sync(
            client,
            token,
            {
                "workouts": [],
                "meals": [
                    {
                        "meal": {
                            "id": "invalid-snapshot-meal",
                            "date": "2026-12-05",
                            "mealType": "lunch",
                            "createdAt": 1,
                            "updatedAt": 1,
                        },
                        "items": [
                            {
                                "id": "invalid-snapshot-item",
                                "foodItemId": "missing",
                                "position": 1,
                                "amount": 100,
                                "unit": "g",
                                "foodSnapshot": bad,
                                "createdAt": 1,
                                "updatedAt": 1,
                            }
                        ],
                    }
                ],
            },
        )
        assert response.status_code == 400, (bad, response.content)
        body = response.json()
        assert body["error"]["code"] == "INVALID_INPUT"
        assert "foodSnapshot" in body["error"]["message"]

    # Direct nutrition sync validation also rejects non-object snapshots.
    with pytest.raises(ToolError) as exc:
        nutrition_services.apply_sync_nutrition(
            user,
            {
                "meals": [
                    {
                        "meal": {
                            "id": "direct-invalid-meal",
                            "date": "2026-12-05",
                            "mealType": "lunch",
                        },
                        "items": [
                            {
                                "id": "direct-invalid-item",
                                "foodItemId": "missing",
                                "amount": 100,
                                "unit": "g",
                                "foodSnapshot": "bad",
                            }
                        ],
                    }
                ]
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert "foodSnapshot" in exc.value.message

    assert get_sync(client, token).json()["workouts"] == []
    assert get_sync(client, token).json()["meals"] == []
