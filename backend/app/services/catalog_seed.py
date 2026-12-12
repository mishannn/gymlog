from __future__ import annotations

import json
import re
import time
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..catalog import (
    CATEGORY_LABELS,
    CATEGORY_ORDER,
    EQUIPMENT_KINDS,
    EQUIPMENT_LABELS,
    EQUIPMENT_ORDER,
    MUSCLE_GROUPS,
    TARGET_LABELS,
    DatasetExercise,
    build_search_text,
    get_alias,
    normalize_text,
    resolve_exercise_muscle_group,
    secondary_muscle_groups,
)
from ..models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
)
from .db_utils import insert_ignore

MEDIA_BASE = "https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/"

KNOWN_TARGETS = [
    "abs",
    "quads",
    "pectorals",
    "lats",
    "delts",
    "glutes",
    "hamstrings",
    "calves",
    "biceps",
    "triceps",
    "forearms",
    "traps",
    "spine",
    "upper back",
    "levator scapulae",
    "serratus anterior",
    "adductors",
    "abductors",
    "cardiovascular system",
]

MUSCLE_LABELS_EN = {
    "chest": "Chest",
    "back": "Back",
    "shoulders": "Shoulders",
    "biceps": "Biceps",
    "triceps": "Triceps",
    "forearms": "Forearms",
    "core": "Core",
    "quads": "Quads",
    "hamstrings": "Hamstrings",
    "glutes": "Glutes",
    "calves": "Calves",
}


def capitalize_words(value: str) -> str:
    return re.sub(
        r"(^|[\s-])([a-z])",
        lambda match: match.group(1) + match.group(2).upper(),
        value,
    )


async def _upsert(session: AsyncSession, model, pk, values: dict[str, Any]) -> None:
    row = await session.get(model, pk)
    if row is None:
        session.add(model(**values))
    else:
        for key, value in values.items():
            setattr(row, key, value)


async def seed_reference(
    session: AsyncSession, targets: list[str] | None = None
) -> None:
    targets = targets or KNOWN_TARGETS
    for index, group in enumerate(MUSCLE_GROUPS, 1):
        await _upsert(
            session,
            MuscleGroup,
            group.id,
            {
                "id": group.id,
                "label_ru": group.label,
                "label_en": MUSCLE_LABELS_EN.get(group.id, capitalize_words(group.id)),
                "hint_ru": group.hint,
                "sort_order": index,
                "growth_base": group.growth_base,
                "size_weight": group.size_weight,
            },
        )
    for index, identifier in enumerate(EQUIPMENT_ORDER, 1):
        await _upsert(
            session,
            Equipment,
            identifier,
            {
                "id": identifier,
                "label_ru": EQUIPMENT_LABELS.get(identifier, capitalize_words(identifier)),
                "label_en": capitalize_words(identifier),
                "kind": EQUIPMENT_KINDS.get(identifier, "other"),
                "sort_order": index,
            },
        )
    for index, identifier in enumerate(CATEGORY_ORDER, 1):
        await _upsert(
            session,
            ExerciseCategory,
            identifier,
            {
                "id": identifier,
                "label_ru": CATEGORY_LABELS.get(identifier, capitalize_words(identifier)),
                "label_en": capitalize_words(identifier),
                "sort_order": index,
            },
        )
    for identifier in sorted(set(targets)):
        await _upsert(
            session,
            ExerciseTarget,
            identifier,
            {
                "id": identifier,
                "label_ru": TARGET_LABELS.get(identifier, capitalize_words(identifier)),
                "label_en": capitalize_words(identifier),
            },
        )
    await session.flush()


async def seed_dataset(
    session: AsyncSession, dataset: list[DatasetExercise]
) -> dict[str, int]:
    targets = sorted({item.get("target") for item in dataset if item.get("target")})
    await seed_reference(session, sorted(set(targets) | set(KNOWN_TARGETS)))

    known_equipment = set(EQUIPMENT_ORDER)
    known_categories = set(CATEGORY_ORDER)
    known_targets = set(targets)
    aliases = 0
    secondary = 0
    chunks = 0
    now = int(time.time() * 1000)

    for offset in range(0, len(dataset), 25):
        chunk = dataset[offset : offset + 25]
        chunks += 1
        ids = [f"ds-{item['id']}" for item in chunk]
        await session.execute(
            delete(ExerciseAlias).where(
                ExerciseAlias.exercise_id.in_(ids), ExerciseAlias.source == "dataset"
            )
        )
        await session.execute(
            delete(ExerciseSecondaryMuscleGroup).where(
                ExerciseSecondaryMuscleGroup.exercise_id.in_(ids)
            )
        )
        for item in chunk:
            alias_ru = get_alias(item["name"])
            name_ru = (item.get("name_ru") or item["name"]).strip()
            primary = resolve_exercise_muscle_group({**item, "aliasRu": alias_ru})
            secondary_groups = secondary_muscle_groups(item, primary)
            equipment_id = item["equipment"] if item["equipment"] in known_equipment else "body weight"
            category_id = item["category"] if item["category"] in known_categories else "waist"
            target_id = item["target"] if item["target"] in known_targets else None
            media = item.get("gif") or item.get("image")
            exercise_id = f"ds-{item['id']}"
            values = {
                "id": exercise_id,
                "dataset_id": item["id"],
                "owner_id": None,
                "name_en": item["name"],
                "name_ru": name_ru,
                "search_text": build_search_text(item["name"], name_ru, alias_ru),
                "primary_muscle_group_id": primary,
                "equipment_id": equipment_id,
                "category_id": category_id,
                "target_id": target_id,
                "instructions_ru": json.dumps(item.get("steps_ru") or [], ensure_ascii=False),
                "media_url": MEDIA_BASE + media if media else None,
                "attribution": item.get("attribution"),
                "is_custom": False,
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
            existing = await session.get(Exercise, exercise_id)
            if existing is None:
                session.add(Exercise(**values))
            else:
                for key, value in values.items():
                    if key in ("id", "created_at"):
                        continue
                    setattr(existing, key, value)
            if alias_ru:
                aliases += 1
                await insert_ignore(
                    session,
                    ExerciseAlias,
                    {
                        "id": f"dsa-{item['id']}-ru",
                        "exercise_id": exercise_id,
                        "alias": alias_ru,
                        "normalized_alias": normalize_text(alias_ru),
                        "locale": "ru",
                        "user_id": None,
                        "source": "dataset",
                    },
                )
            for index, group_id in enumerate(secondary_groups, 1):
                secondary += 1
                await insert_ignore(
                    session,
                    ExerciseSecondaryMuscleGroup,
                    {
                        "exercise_id": exercise_id,
                        "muscle_group_id": group_id,
                        "position": index,
                    },
                )
        await session.flush()
    return {"exercises": len(dataset), "aliases": aliases, "secondary": secondary, "chunks": chunks}
