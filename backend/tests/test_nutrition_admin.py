"""Admin presentation for the food catalog."""

import pytest
from django.contrib import admin as django_admin
from django.test import Client
from django.urls import reverse

from apps.accounts import services
from apps.nutrition.admin import FoodItemAdmin
from apps.nutrition.models import FoodItem

pytestmark = pytest.mark.django_db


def _admin_client():
    admin_user = services.create_user(
        "food-admin@example.com", "password12345", "Food Admin", "admin", True, None
    )
    client = Client()
    client.force_login(admin_user)
    return client


def test_food_admin_columns_dates_and_name_first():
    created_at = 1_767_225_600_000  # 2026-01-01 00:00:00 UTC
    updated_at = 1_767_229_200_000  # 2026-01-01 01:00:00 UTC
    FoodItem.objects.create(
        id="550e8400-e29b-41d4-a716-446655440000",
        owner=None,
        name="Овсянка",
        normalized_name="овсянка",
        default_unit="g",
        calories=350,
        is_active=True,
        created_at=created_at,
        updated_at=updated_at,
    )

    model_admin = django_admin.site._registry[FoodItem]
    assert isinstance(model_admin, FoodItemAdmin)
    assert model_admin.list_display[0] == "name"
    assert model_admin.list_display_links == ("name",)
    assert "id" not in model_admin.list_display

    client = _admin_client()
    response = client.get(reverse("admin:nutrition_fooditem_changelist"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Овсянка" in body
    assert "Common" in body
    assert "2026-01-01 00:00:00 UTC" in body
    assert "2026-01-01 01:00:00 UTC" in body
    assert str(created_at) not in body
    assert str(updated_at) not in body


def test_food_admin_add_sets_normalized_name_and_timestamps():
    client = _admin_client()
    response = client.post(
        reverse("admin:nutrition_fooditem_add"),
        {
            "name": "  Гречка  ",
            "owner": "",
            "default_unit": "g",
            "calories": "343",
            "protein": "12.6",
            "fat": "3.3",
            "carbs": "62",
            "is_active": "on",
            "_save": "Save",
        },
    )
    assert response.status_code == 302, response.content.decode()[:1000]
    food = FoodItem.objects.get(name="Гречка")
    assert food.owner_id is None
    assert food.normalized_name == "гречка"
    assert food.created_at > 0
    assert food.updated_at >= food.created_at
