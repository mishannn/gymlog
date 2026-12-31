"""Idempotent seed of reference vocabularies and the exercise dataset."""

from __future__ import annotations

import json
from pathlib import Path

from django.db import transaction

from .models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
)
from .normalization import (
    KNOWN_TARGETS_CONST,
    build_search_text,
    capitalize_words,
    get_alias,
    known_targets,
    load_catalog_defs,
    load_dataset_catalog,
    normalize_text,
    resolve_exercise_muscle_group,
    secondary_muscle_groups,
)
from .utils import as_str, chunked, now_ms


def seed_reference(targets: list[str] | None = None) -> dict[str, int]:
    """Upsert vocabulary rows (muscle groups, equipment, categories, targets)."""
    defs = load_catalog_defs()
    if targets is None:
        targets = known_targets() or list(KNOWN_TARGETS_CONST)

    with transaction.atomic():
        for index, group in enumerate(defs.muscle_groups, start=1):
            group_id = group["id"]
            label_en = defs.muscle_labels_en.get(group_id) or capitalize_words(group_id)
            hint = group.get("hint") or None
            MuscleGroup.objects.update_or_create(
                id=group_id,
                defaults={
                    "label_ru": group.get("label") or capitalize_words(group_id),
                    "label_en": label_en,
                    "hint_ru": hint,
                    "sort_order": index,
                    "growth_base": group.get("growth_base"),
                    "size_weight": group.get("size_weight"),
                },
            )

        for index, identifier in enumerate(defs.equipment_order, start=1):
            label_ru = defs.equipment_labels.get(identifier) or capitalize_words(identifier)
            kind = defs.equipment_kinds.get(identifier) or "other"
            Equipment.objects.update_or_create(
                id=identifier,
                defaults={
                    "label_ru": label_ru,
                    "label_en": capitalize_words(identifier),
                    "kind": kind,
                    "sort_order": index,
                },
            )

        for index, identifier in enumerate(defs.category_order, start=1):
            label_ru = defs.category_labels.get(identifier) or capitalize_words(identifier)
            ExerciseCategory.objects.update_or_create(
                id=identifier,
                defaults={
                    "label_ru": label_ru,
                    "label_en": capitalize_words(identifier),
                    "sort_order": index,
                },
            )

        seen: set[str] = set()
        sorted_targets: list[str] = []
        for value in targets:
            if value and value not in seen:
                seen.add(value)
                sorted_targets.append(value)
        sorted_targets.sort()
        for identifier in sorted_targets:
            label_ru = defs.target_labels.get(identifier) or capitalize_words(identifier)
            ExerciseTarget.objects.update_or_create(
                id=identifier,
                defaults={
                    "label_ru": label_ru,
                    "label_en": capitalize_words(identifier),
                },
            )

    return {
        "muscle_groups": len(defs.muscle_groups),
        "equipment": len(defs.equipment_order),
        "categories": len(defs.category_order),
        "targets": len(sorted_targets),
    }


def seed_dataset(dataset: list[dict], *, now: int | None = None) -> dict[str, int]:
    """Upsert the exercise dataset and its aliases/secondary muscle groups.

    Mirrors exercises.Service.SeedDataset. Dataset exercise ids are preserved as
    ``ds-<dataset id>``; re-running is idempotent and refreshes dataset rows,
    dataset aliases and secondary muscle links.
    """
    defs = load_catalog_defs()
    timestamp = now if now is not None else now_ms()

    target_set: set[str] = set()
    for raw in dataset:
        target = as_str(raw.get("target"))
        if target:
            target_set.add(target)
    for known in known_targets():
        if known:
            target_set.add(known)

    with transaction.atomic():
        seed_reference(sorted(target_set))

        known_equipment = set(defs.equipment_order)
        known_categories = set(defs.category_order)

        exercise_ids: list[str] = []
        prepared: list[dict] = []
        alias_rows: list[ExerciseAlias] = []
        secondary_rows: list[ExerciseSecondaryMuscleGroup] = []
        alias_count = 0
        secondary_count = 0

        for raw in dataset:
            dataset_id = as_str(raw.get("id"))
            exercise_id = "ds-" + dataset_id
            name = as_str(raw.get("name"))
            raw_name_ru = as_str(raw.get("name_ru"))
            name_ru = raw_name_ru.strip()
            if not name_ru:
                name_ru = name.strip()
            alias_ru = get_alias(name) or ""

            exercise_data = {
                "name": name,
                "name_ru": raw_name_ru,
                "alias_ru": alias_ru,
                "category": as_str(raw.get("category")),
                "target": as_str(raw.get("target")),
                "secondary_muscles": list(raw.get("secondary_muscles") or []),
            }
            primary = resolve_exercise_muscle_group(exercise_data)
            secondary = secondary_muscle_groups(exercise_data, primary)

            equipment_id = as_str(raw.get("equipment"))
            if equipment_id not in known_equipment:
                equipment_id = "body weight"
            category_id = as_str(raw.get("category"))
            if category_id not in known_categories:
                category_id = "waist"
            target_value = as_str(raw.get("target"))
            target_id = target_value if target_value else None

            image = as_str(raw.get("image"))
            media = as_str(raw.get("gif"))
            if not media:
                media = image
            media_base = defs.media_base or ""
            image_url = (media_base + image) if image else None
            media_url = (media_base + media) if media else None
            attribution = as_str(raw.get("attribution"))
            attribution_value = attribution if attribution else None
            steps = raw.get("steps_ru")
            instructions = steps if isinstance(steps, list) else []

            exercise_ids.append(exercise_id)
            prepared.append(
                {
                    "id": exercise_id,
                    "dataset_id": dataset_id,
                    "name_en": name,
                    "name_ru": name_ru,
                    "search_text": build_search_text(name, name_ru, alias_ru),
                    "primary_muscle_group_id": primary,
                    "equipment_id": equipment_id,
                    "category_id": category_id,
                    "target_id": target_id,
                    "instructions_ru": instructions,
                    "image_url": image_url,
                    "media_url": media_url,
                    "attribution": attribution_value,
                }
            )

            if alias_ru:
                alias_count += 1
                alias_rows.append(
                    ExerciseAlias(
                        id="dsa-" + dataset_id + "-ru",
                        exercise_id=exercise_id,
                        alias=alias_ru,
                        normalized_alias=normalize_text(alias_ru),
                        locale="ru",
                        user_id=None,
                        source="dataset",
                    )
                )
            for index, group_id in enumerate(secondary, start=1):
                secondary_count += 1
                secondary_rows.append(
                    ExerciseSecondaryMuscleGroup(
                        exercise_id=exercise_id,
                        muscle_group_id=group_id,
                        position=index,
                    )
                )

        # Remove previous dataset-owned extras for these exercises.
        for part in chunked(exercise_ids, 400):
            ExerciseAlias.objects.filter(
                exercise_id__in=part, source="dataset"
            ).delete()
            ExerciseSecondaryMuscleGroup.objects.filter(
                exercise_id__in=part
            ).delete()

        existing_by_id: dict[str, Exercise] = {}
        for part in chunked(exercise_ids, 400):
            for row in Exercise.objects.filter(id__in=part):
                existing_by_id[row.id] = row

        to_create: list[Exercise] = []
        to_update: list[Exercise] = []
        for item in prepared:
            existing = existing_by_id.get(item["id"])
            if existing is None:
                to_create.append(
                    Exercise(
                        id=item["id"],
                        dataset_id=item["dataset_id"],
                        owner_id=None,
                        name_en=item["name_en"],
                        name_ru=item["name_ru"],
                        search_text=item["search_text"],
                        primary_muscle_group_id=item["primary_muscle_group_id"],
                        equipment_id=item["equipment_id"],
                        category_id=item["category_id"],
                        target_id=item["target_id"],
                        instructions_ru=item["instructions_ru"],
                        image_url=item["image_url"],
                        media_url=item["media_url"],
                        attribution=item["attribution"],
                        is_custom=False,
                        is_active=True,
                        created_at=timestamp,
                        updated_at=timestamp,
                    )
                )
            else:
                existing.dataset_id = item["dataset_id"]
                existing.owner_id = None
                existing.name_en = item["name_en"]
                existing.name_ru = item["name_ru"]
                existing.search_text = item["search_text"]
                existing.primary_muscle_group_id = item["primary_muscle_group_id"]
                existing.equipment_id = item["equipment_id"]
                existing.category_id = item["category_id"]
                existing.target_id = item["target_id"]
                existing.instructions_ru = item["instructions_ru"]
                existing.image_url = item["image_url"]
                existing.media_url = item["media_url"]
                existing.attribution = item["attribution"]
                existing.is_custom = False
                existing.is_active = True
                existing.updated_at = timestamp
                to_update.append(existing)

        if to_create:
            Exercise.objects.bulk_create(to_create, batch_size=200)
        if to_update:
            Exercise.objects.bulk_update(
                to_update,
                [
                    "dataset_id",
                    "owner_id",
                    "name_en",
                    "name_ru",
                    "search_text",
                    "primary_muscle_group",
                    "equipment",
                    "category",
                    "target",
                    "instructions_ru",
                    "image_url",
                    "media_url",
                    "attribution",
                    "is_custom",
                    "is_active",
                    "updated_at",
                ],
                batch_size=100,
            )
        if alias_rows:
            ExerciseAlias.objects.bulk_create(
                alias_rows, batch_size=200, ignore_conflicts=True
            )
        if secondary_rows:
            ExerciseSecondaryMuscleGroup.objects.bulk_create(
                secondary_rows, batch_size=200, ignore_conflicts=True
            )

    chunks = (len(dataset) + 24) // 25 if dataset else 0
    return {
        "exercises": len(dataset),
        "aliases": alias_count,
        "secondary": secondary_count,
        "chunks": chunks,
    }


def seed_catalog(dataset_path: str | Path | None = None, *, now: int | None = None) -> dict[str, int]:
    """Load the embedded (or custom) dataset JSON and seed it."""
    if dataset_path:
        with Path(dataset_path).open("r", encoding="utf-8") as handle:
            dataset = json.load(handle)
    else:
        dataset = load_dataset_catalog()
    return seed_dataset(dataset, now=now)
