"""Tests for the public read-only common catalog endpoint and common foods."""

from __future__ import annotations

import re

import pytest
from django.contrib import admin as django_admin
from django.db import IntegrityError, transaction
from django.test import Client, override_settings

from apps.accounts.models import User
from apps.nutrition.models import FoodItem
from apps.training import services as training_services
from apps.training.models import Exercise, ExerciseSecondaryMuscleGroup

pytestmark = pytest.mark.django_db

DATASET = [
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
        "id": "0001",
        "name": "3/4 sit-up",
        "name_ru": "Скручивания 3/4",
        "category": "waist",
        "equipment": "body weight",
        "target": "abs",
        "muscle_group": "hip flexors",
        "secondary_muscles": ["hip flexors", "lower back"],
        "steps_ru": ["Лечь", "Подняться"],
        "image": "images/0001.jpg",
        "gif": "videos/0001.gif",
        "attribution": "test",
    },
]


@pytest.fixture
def seeded():
    training_services.seed_dataset(DATASET)


def make_user(email: str) -> User:
    return User.objects.create_user(
        email=email, password="password12345", name="Catalog Tester"
    )


def make_food(*, food_id: str, name: str, normalized: str, owner=None, **extra) -> FoodItem:
    defaults = {
        "id": food_id,
        "owner": owner,
        "name": name,
        "normalized_name": normalized,
        "default_unit": "g",
        "is_active": True,
        "created_at": 100,
        "updated_at": 200,
    }
    defaults.update(extra)
    return FoodItem.objects.create(**defaults)


def test_anonymous_common_catalog_filters_personal_and_inactive_rows(seeded):
    user = make_user("catalog-personal@example.com")
    custom = training_services.create_custom_exercise(
        user,
        {"name": "Personal Press", "nameRu": "Личный жим", "muscleGroup": "chest", "equipment": "barbell"},
    )
    make_food(
        food_id="personal-food",
        name="Personal Apple",
        normalized="personal apple",
        owner=user,
        calories=50,
    )
    common_food = make_food(
        food_id="common-food-b",
        name="Common Apple",
        normalized="common apple",
        owner=None,
        calories=52.0,
        protein=0.3,
        fat=0.2,
        carbs=14.0,
        created_at=300,
        updated_at=400,
    )
    make_food(
        food_id="common-food-inactive",
        name="Hidden Apple",
        normalized="hidden apple",
        owner=None,
        is_active=False,
    )

    reference = Exercise.objects.get(id="ds-0001")
    Exercise.objects.create(
        id="common-inactive",
        dataset_id=None,
        owner_id=None,
        name_en="Hidden Move",
        name_ru="Скрытое движение",
        search_text="hidden move",
        primary_muscle_group_id=reference.primary_muscle_group_id,
        equipment_id=reference.equipment_id,
        category_id=reference.category_id,
        target_id=None,
        instructions_ru=[],
        media_url=None,
        attribution=None,
        is_custom=False,
        is_active=False,
        created_at=1,
        updated_at=1,
    )

    client = Client()
    response = client.get(
        "/api/catalog/common",
        HTTP_AUTHORIZATION="Bearer ignored",
        HTTP_COOKIE="session_token=ignored",
    )
    assert response.status_code == 200
    assert not response.cookies
    data = response.json()
    assert set(data) == {"revision", "unchanged", "exercises", "foods"}
    assert data["unchanged"] is False
    assert re.fullmatch(r"[0-9a-f]{64}", data["revision"])

    exercises = data["exercises"]
    assert [item["id"] for item in exercises] == ["ds-0001", "ds-0025"]
    assert custom["id"] not in {item["id"] for item in exercises}
    assert "common-inactive" not in {item["id"] for item in exercises}

    expected_exercise_keys = {
        "id",
        "datasetId",
        "name",
        "nameRu",
        "category",
        "equipment",
        "target",
        "muscleGroup",
        "secondaryMuscles",
        "instructionStepsRu",
        "instructionStepsEn",
        "imagePath",
        "gifPath",
        "attribution",
        "createdAt",
        "updatedAt",
    }
    first = exercises[0]
    assert set(first) == expected_exercise_keys
    assert first["datasetId"] == "0001"
    assert first["name"] == "3/4 sit-up"
    assert first["nameRu"] == "Скручивания 3/4"
    assert first["category"] == "waist"
    assert first["equipment"] == "body weight"
    assert first["target"] == "abs"
    assert first["muscleGroup"] == reference.primary_muscle_group_id
    assert first["secondaryMuscles"] == list(
        ExerciseSecondaryMuscleGroup.objects.filter(exercise_id="ds-0001")
        .order_by("position")
        .values_list("muscle_group_id", flat=True)
    )
    assert first["instructionStepsRu"] == ["Лечь", "Подняться"]
    assert first["instructionStepsEn"] == []
    assert first["imagePath"].endswith("images/0001.jpg")
    assert first["gifPath"].endswith("videos/0001.gif")
    assert first["attribution"] == "test"
    assert isinstance(first["createdAt"], int)
    assert isinstance(first["updatedAt"], int)

    second = exercises[1]
    assert second["datasetId"] == "0025"
    assert second["name"] == "barbell bench press"
    assert second["target"] == "pectorals"

    assert data["foods"] == [
        {
            "id": common_food.id,
            "name": "Common Apple",
            "normalizedName": "common apple",
            "defaultUnit": "g",
            "calories": 52.0,
            "protein": 0.3,
            "fat": 0.2,
            "carbs": 14.0,
            "createdAt": 300,
            "updatedAt": 400,
        }
    ]
    assert "personal-food" not in {item["id"] for item in data["foods"]}
    assert "common-food-inactive" not in {item["id"] for item in data["foods"]}


def test_common_catalog_known_revision_and_stable_hash(seeded):
    client = Client()
    first = client.get("/api/catalog/common").json()
    second = client.get("/api/catalog/common").json()
    assert first["revision"] == second["revision"]
    assert first["exercises"] == second["exercises"]
    assert first["foods"] == second["foods"]

    unchanged = client.get(
        "/api/catalog/common", {"knownRevision": first["revision"]}
    )
    assert unchanged.status_code == 200
    assert unchanged.json() == {
        "revision": first["revision"],
        "unchanged": True,
        "exercises": [],
        "foods": [],
    }

    stale = client.get("/api/catalog/common", {"knownRevision": "not-current"})
    assert stale.status_code == 200
    stale_data = stale.json()
    assert stale_data["revision"] == first["revision"]
    assert stale_data["unchanged"] is False
    assert stale_data["exercises"] == first["exercises"]
    assert stale_data["foods"] == first["foods"]

    # Personal rows do not affect the common revision.
    user = make_user("catalog-revision@example.com")
    make_food(
        food_id="revision-personal-food",
        name="Personal Food",
        normalized="personal food",
        owner=user,
    )
    assert client.get("/api/catalog/common").json()["revision"] == first["revision"]

    # Changing common content changes the revision.
    make_food(
        food_id="revision-common-food",
        name="Common Food",
        normalized="common food",
        owner=None,
    )
    changed = client.get("/api/catalog/common").json()
    assert changed["revision"] != first["revision"]
    assert [item["id"] for item in changed["foods"]] == ["revision-common-food"]


def test_common_catalog_rejects_write_methods(seeded):
    client = Client()
    for method in ("post", "put", "patch", "delete"):
        response = getattr(client, method)(
            "/api/catalog/common", data="{}", content_type="application/json"
        )
        assert response.status_code == 405
        assert response.json() == {
            "ok": False,
            "error": {"code": "NOT_FOUND", "message": "Method Not Allowed"},
        }


def test_common_food_owner_null_and_unique_constraints():
    user_a = make_user("common-food-a@example.com")
    user_b = make_user("common-food-b@example.com")
    common = make_food(
        food_id="common-uniq",
        name="Common",
        normalized="common name",
        owner=None,
    )
    assert common.owner_id is None

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_food(
                food_id="common-uniq-duplicate",
                name="Common Again",
                normalized="common name",
                owner=None,
            )

    make_food(
        food_id="personal-uniq-a",
        name="Personal",
        normalized="common name",
        owner=user_a,
    )
    make_food(
        food_id="personal-uniq-b",
        name="Personal",
        normalized="common name",
        owner=user_b,
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_food(
                food_id="personal-uniq-dup",
                name="Personal Dup",
                normalized="common name",
                owner=user_a,
            )

    assert django_admin.site.is_registered(FoodItem)
    assert not FoodItem.objects.filter(owner__isnull=True).exclude(pk=common.id).exists()


@override_settings(APP_ORIGIN="https://app.example")
def test_common_catalog_cors_preflight_and_response(seeded):
    client = Client()
    preflight = client.options(
        "/api/catalog/common",
        HTTP_ORIGIN="https://app.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    assert preflight.status_code == 204
    assert preflight["Access-Control-Allow-Origin"] == "https://app.example"
    assert preflight["Access-Control-Allow-Methods"] == "GET, POST, PATCH, OPTIONS"
    assert preflight["Access-Control-Allow-Headers"] == "Authorization, Content-Type"
    assert preflight["Access-Control-Max-Age"] == "86400"
    assert preflight["Vary"] == "Origin"

    response = client.get(
        "/api/catalog/common",
        HTTP_ORIGIN="https://app.example",
    )
    assert response.status_code == 200
    assert response["Access-Control-Allow-Origin"] == "https://app.example"
    assert response["Access-Control-Allow-Methods"] == "GET, POST, PATCH, OPTIONS"
    assert response["Access-Control-Allow-Headers"] == "Authorization, Content-Type"
    assert "Origin" in response["Vary"]
