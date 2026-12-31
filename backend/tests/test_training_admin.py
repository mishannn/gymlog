"""Admin registration for the exercise catalog."""

import pytest
from django.contrib import admin as django_admin
from django.test import Client
from django.urls import reverse

from apps.accounts import services
from apps.training.models import (
    Equipment,
    Exercise,
    ExerciseCategory,
    ExerciseTarget,
    MuscleGroup,
)

pytestmark = pytest.mark.django_db


def test_exercise_catalog_is_registered_and_visible_in_admin():
    Exercise  # imported model must be registered
    assert django_admin.site.is_registered(Exercise)

    MuscleGroup.objects.create(id="chest", label_ru="Грудь", label_en="Chest", sort_order=1)
    Equipment.objects.create(
        id="barbell", label_ru="Штанга", label_en="Barbell", kind="free_weight", sort_order=1
    )
    ExerciseCategory.objects.create(
        id="chest", label_ru="Грудь", label_en="Chest", sort_order=1
    )
    ExerciseTarget.objects.create(id="pectorals", label_ru="Грудные", label_en="Pectorals")
    exercise = Exercise.objects.create(
        id="ds-test",
        dataset_id="test",
        owner_id=None,
        name_en="Test bench press",
        name_ru="Тестовый жим лёжа",
        search_text="test bench press тестовый жим лёжа",
        primary_muscle_group_id="chest",
        equipment_id="barbell",
        category_id="chest",
        target_id="pectorals",
        instructions_ru=["Лечь", "Жать"],
        image_url="https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/images/test.jpg",
        media_url="https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/videos/test.gif",
        is_custom=False,
        is_active=True,
        created_at=1,
        updated_at=2,
    )

    admin_user = services.create_user(
        "catalog-admin@example.com", "password12345", "Catalog Admin", "admin", True, None
    )
    client = Client()
    client.force_login(admin_user)

    changelist = client.get(reverse("admin:training_exercise_changelist"))
    assert changelist.status_code == 200
    body = changelist.content.decode()
    assert "Тестовый жим лёжа" in body
    assert "Common" in body
    assert "Open image" in body
    assert "Open GIF" in body

    change = client.get(reverse("admin:training_exercise_change", args=[exercise.pk]))
    assert change.status_code == 200
    change_body = change.content.decode()
    assert "Тестовый жим лёжа" in change_body
    assert 'name="image_url"' in change_body
    assert 'name="media_url"' in change_body
    assert 'name="attribution"' in change_body

    for model in (MuscleGroup, Equipment, ExerciseCategory, ExerciseTarget):
        assert django_admin.site.is_registered(model)
