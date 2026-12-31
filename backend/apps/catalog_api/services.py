"""Read-only serialization of the public common catalog."""

from __future__ import annotations

import hashlib
import json

from apps.nutrition.models import FoodItem
from apps.training.models import Exercise, ExerciseSecondaryMuscleGroup
from apps.training.utils import parse_instructions


def _exercise_item(row: Exercise, secondary_ids: list[str]) -> dict:
    return {
        "id": row.id,
        "datasetId": row.dataset_id or None,
        "name": row.name_en,
        "nameRu": row.name_ru,
        "category": row.category_id,
        "equipment": row.equipment_id,
        "target": row.target_id or "",
        "muscleGroup": row.primary_muscle_group_id,
        "secondaryMuscles": secondary_ids,
        "instructionStepsRu": parse_instructions(row.instructions_ru),
        "instructionStepsEn": [],
        "imagePath": row.image_url or None,
        "gifPath": row.media_url or None,
        "attribution": row.attribution or None,
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }


def _food_item(row: FoodItem) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "normalizedName": row.normalized_name,
        "defaultUnit": row.default_unit,
        "calories": row.calories,
        "protein": row.protein,
        "fat": row.fat,
        "carbs": row.carbs,
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }


def common_catalog_content() -> tuple[list[dict], list[dict]]:
    """Return active common exercises and foods in stable id order."""
    exercise_rows = list(
        Exercise.objects.filter(owner_id__isnull=True, is_active=True).order_by("id")
    )
    secondary: dict[str, list[str]] = {}
    links = (
        ExerciseSecondaryMuscleGroup.objects.filter(
            exercise__owner_id__isnull=True,
            exercise__is_active=True,
        )
        .order_by("exercise_id", "position", "pk")
        .values_list("exercise_id", "muscle_group_id")
    )
    for exercise_id, muscle_group_id in links:
        secondary.setdefault(exercise_id, []).append(muscle_group_id)

    exercises = [
        _exercise_item(row, secondary.get(row.id, []))
        for row in exercise_rows
    ]

    food_rows = list(
        FoodItem.objects.filter(owner__isnull=True, is_active=True).order_by("id")
    )
    foods = [_food_item(row) for row in food_rows]
    return exercises, foods


def _without_timestamps(items: list[dict]) -> list[dict]:
    """Content identity excludes audit timestamps so an idempotent re-seed
    does not invalidate every client replica."""
    return [
        {key: value for key, value in item.items() if key not in {"createdAt", "updatedAt"}}
        for item in items
    ]


def catalog_revision(exercises: list[dict], foods: list[dict]) -> str:
    """Stable hex hash of the serialized common content."""
    canonical = json.dumps(
        {"exercises": _without_timestamps(exercises), "foods": _without_timestamps(foods)},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_common_catalog(known_revision: str | None = None) -> dict:
    exercises, foods = common_catalog_content()
    revision = catalog_revision(exercises, foods)
    if known_revision is not None and known_revision == revision:
        return {
            "revision": revision,
            "unchanged": True,
            "exercises": [],
            "foods": [],
        }
    return {
        "revision": revision,
        "unchanged": False,
        "exercises": exercises,
        "foods": foods,
    }
