from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..catalog import (
    EQUIPMENT_ORDER,
    build_search_text,
    get_alias,
    normalize_text,
    resolve_exercise_muscle_group,
    secondary_muscle_groups,
)
from ..errors import ToolError
from ..models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
    SetEntry,
    Workout,
    WorkoutExercise,
)
from ..timeutils import is_date_key
from .db_utils import insert_ignore
from .exercises import (
    load_exercise_rows,
    load_secondary_groups,
    to_exercise_ref,
)
from .workouts import assemble_bundles, get_user_profile, validate_set

MUSCLE_GROUPS_FALLBACK = {
    "chest": "chest",
    "back": "back",
    "shoulders": "shoulders",
    "biceps": "upper arms",
    "triceps": "upper arms",
    "forearms": "lower arms",
    "core": "waist",
    "quads": "upper legs",
    "hamstrings": "upper legs",
    "glutes": "upper legs",
    "calves": "lower legs",
}


def js_number_string(value: int | float) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def deterministic_id(*parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).digest()[:16]
    data = bytearray(digest)
    data[6] = (data[6] & 0x0F) | 0x40
    data[8] = (data[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(data)))


def merge_notes(server: str | None, client: str | None) -> str | None:
    left = (server or "").strip()
    right = (client or "").strip()
    if not left:
        return right or None
    if not right:
        return left
    if left == right:
        return left
    if right in left:
        return left
    if left in right:
        return right
    return f"{left}\n\n---\n\n{right}"


def _string(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    number = _number(value)
    return int(number) if number is not None else None


def normalize_incoming_workout(input_data: dict[str, Any]) -> dict[str, Any]:
    workout = input_data.get("workout") or {}
    workout_id = workout.get("id")
    if not isinstance(workout_id, str) or not workout_id:
        raise ToolError("INVALID_INPUT", "The workout has no id.")
    if not is_date_key(workout.get("date")):
        raise ToolError(
            "INVALID_INPUT", f"Invalid workout date {workout_id}: YYYY-MM-DD"
        )
    seen_exercises: set[str] = set()
    exercises = []
    for item in input_data.get("exercises") or []:
        exercise_id = item.get("exerciseId")
        if not isinstance(exercise_id, str) or not exercise_id:
            raise ToolError("INVALID_INPUT", "The exercise has no exerciseId.")
        if exercise_id in seen_exercises:
            raise ToolError(
                "INVALID_INPUT",
                f"Exercise {exercise_id} appears twice in the workout; merge the sets.",
            )
        seen_exercises.add(exercise_id)
        seen_sets: set[str] = set()
        sets = []
        for set_value in item.get("sets") or []:
            set_id = set_value.get("id")
            if not isinstance(set_id, str) or not set_id:
                raise ToolError("INVALID_INPUT", "The set has no id.")
            if set_id in seen_sets:
                raise ToolError("INVALID_INPUT", f"Set {set_id} appears twice.")
            seen_sets.add(set_id)
            weight = _number(set_value.get("weight"))
            reps = _number(set_value.get("reps"))
            if weight is None or reps is None:
                raise ToolError("INVALID_INPUT", "Set weight and reps are required.")
            validate_set({"weight": weight, "reps": int(reps)})
            sets.append(set_value)
        exercises.append({**item, "sets": sets})
    return {"workout": workout, "exercises": exercises}


async def _load_lookups(session: AsyncSession) -> dict[str, set[str]]:
    equipment_ids = set((await session.execute(select(Equipment.id))).scalars().all())
    category_ids = set(
        (await session.execute(select(ExerciseCategory.id))).scalars().all()
    )
    target_ids = set((await session.execute(select(ExerciseTarget.id))).scalars().all())
    group_ids = set((await session.execute(select(MuscleGroup.id))).scalars().all())
    return {
        "equipmentIds": equipment_ids,
        "categoryIds": category_ids,
        "targetIds": target_ids,
        "groupIds": group_ids,
    }


def _normalize_equipment(value: str | None, lookups: dict[str, set[str]]) -> str:
    if value and value in lookups["equipmentIds"]:
        return value
    normalized = normalize_text(value or "")
    for candidate in EQUIPMENT_ORDER:
        if normalize_text(candidate) == normalized and candidate in lookups["equipmentIds"]:
            return candidate
    return "body weight"


def _choose_category(category: str | None, group_id: str, lookups: dict[str, set[str]]) -> str:
    if category and category in lookups["categoryIds"]:
        return category
    mapped = MUSCLE_GROUPS_FALLBACK.get(group_id)
    if mapped and mapped in lookups["categoryIds"]:
        return mapped
    return "waist" if "waist" in lookups["categoryIds"] else next(iter(lookups["categoryIds"]), "waist")


async def _insert_exercise_extras(
    session: AsyncSession,
    exercise_id: str,
    user_id: str,
    alias_ru: str | None,
    name_ru: str | None,
    secondary: list[str],
) -> None:
    aliases = list(dict.fromkeys(value for value in (alias_ru, name_ru) if value))
    for alias in aliases:
        await insert_ignore(
            session,
            ExerciseAlias,
            {
                "id": str(uuid.uuid4()),
                "exercise_id": exercise_id,
                "alias": alias,
                "normalized_alias": normalize_text(alias),
                "locale": "ru" if __import__("re").search(r"[а-яё]", alias, __import__("re").I) else "en",
                "user_id": user_id,
                "source": "user",
            },
        )
    for index, group_id in enumerate(secondary, 1):
        await insert_ignore(
            session,
            ExerciseSecondaryMuscleGroup,
            {
                "exercise_id": exercise_id,
                "muscle_group_id": group_id,
                "position": index,
            },
        )


async def merge_custom_exercises(
    session: AsyncSession, user_id: str, incoming: list[dict[str, Any]]
) -> dict[str, str]:
    lookups = await _load_lookups(session)
    remap: dict[str, str] = {}
    now = int(time.time() * 1000)
    ids = list(dict.fromkeys(item.get("id") for item in incoming if item.get("id")))
    existing_by_id: dict[str, Exercise] = {}
    for index in range(0, len(ids), 50):
        part = ids[index : index + 50]
        rows = (
            await session.execute(select(Exercise).where(Exercise.id.in_(part)))
        ).scalars().all()
        for row in rows:
            existing_by_id[row.id] = row

    for item in incoming:
        item_id = item.get("id")
        name = item.get("name")
        if not item_id or not name:
            continue
        existing = existing_by_id.get(item_id)
        existing_name = (
            normalize_text(existing.name_ru or existing.name_en) if existing else None
        )
        incoming_name = normalize_text(item.get("nameRu") or name)
        can_reuse = (
            existing is None
            or (
                (existing.owner_id == user_id or existing.owner_id is None)
                and (not existing_name or existing_name == incoming_name)
            )
        )

        target_id = item_id
        if existing and not can_reuse:
            target_id = deterministic_id("exercise", user_id, item_id, incoming_name)
            remap[item_id] = target_id
        if existing and can_reuse and existing.owner_id != user_id:
            target_id = deterministic_id("exercise", user_id, item_id, incoming_name)
            remap[item_id] = target_id

        raw = {
            "name": name,
            "name_ru": item.get("nameRu") or name,
            "category": item.get("category") or "",
            "equipment": item.get("equipment") or "body weight",
            "target": item.get("target") or "",
            "muscle_group": item.get("muscleGroup") or "",
            "secondary_muscles": item.get("secondaryMuscles") or [],
        }
        primary = (
            item.get("muscleGroup")
            if item.get("muscleGroup") in lookups["groupIds"]
            else resolve_exercise_muscle_group(raw)
        )
        secondary = secondary_muscle_groups(raw, primary)
        category = _choose_category(item.get("category"), primary, lookups)
        equipment_id = _normalize_equipment(item.get("equipment"), lookups)
        target_id_value = (
            item.get("target")
            if item.get("target") and item.get("target") in lookups["targetIds"]
            else None
        )
        alias_ru = (item.get("aliasRu") or "").strip() or get_alias(name)
        name_ru = (item.get("nameRu") or alias_ru or name).strip()
        instructions = item.get("instructionStepsRu") or []
        media_url = item.get("mediaUrl")
        is_active = item.get("isActive") is not False
        updated_at = item.get("updatedAt") or now

        already_owned = existing and existing.owner_id == user_id and can_reuse
        if already_owned:
            incoming_updated = item.get("updatedAt") or 0
            if incoming_updated <= (existing.updated_at or 0):
                continue
            existing.name_en = name
            existing.name_ru = name_ru
            existing.search_text = build_search_text(name, name_ru, alias_ru)
            existing.primary_muscle_group_id = primary
            existing.equipment_id = equipment_id
            existing.category_id = category
            existing.target_id = target_id_value
            existing.instructions_ru = json.dumps(instructions, ensure_ascii=False)
            existing.media_url = media_url
            existing.attribution = item.get("attribution")
            existing.is_active = is_active
            existing.updated_at = updated_at
            await session.execute(
                ExerciseSecondaryMuscleGroup.__table__.delete().where(
                    ExerciseSecondaryMuscleGroup.exercise_id == existing.id
                )
            )
            await _insert_exercise_extras(
                session, existing.id, user_id, alias_ru, item.get("nameRu"), secondary
            )
            continue

        if existing is None:
            await insert_ignore(
                session,
                Exercise,
                {
                    "id": target_id,
                    "dataset_id": None,
                    "owner_id": user_id,
                    "name_en": name,
                    "name_ru": name_ru,
                    "search_text": build_search_text(name, name_ru, alias_ru),
                    "primary_muscle_group_id": primary,
                    "equipment_id": equipment_id,
                    "category_id": category,
                    "target_id": target_id_value,
                    "instructions_ru": json.dumps(instructions, ensure_ascii=False),
                    "media_url": media_url,
                    "attribution": item.get("attribution"),
                    "is_custom": True,
                    "is_active": is_active,
                    "created_at": item.get("createdAt") or now,
                    "updated_at": updated_at,
                },
            )
        else:
            await insert_ignore(
                session,
                Exercise,
                {
                    "id": target_id,
                    "dataset_id": None,
                    "owner_id": user_id,
                    "name_en": name,
                    "name_ru": name_ru,
                    "search_text": build_search_text(name, name_ru, alias_ru),
                    "primary_muscle_group_id": primary,
                    "equipment_id": equipment_id,
                    "category_id": category,
                    "target_id": target_id_value,
                    "instructions_ru": json.dumps(instructions, ensure_ascii=False),
                    "media_url": media_url,
                    "attribution": item.get("attribution"),
                    "is_custom": True,
                    "is_active": is_active,
                    "created_at": item.get("createdAt") or now,
                    "updated_at": updated_at,
                },
            )
        await _insert_exercise_extras(
            session, target_id, user_id, alias_ru, item.get("nameRu"), secondary
        )
    return remap


async def _apply_workout_deletions(
    session: AsyncSession, user_id: str, ids: list[str]
) -> None:
    if not ids:
        return
    now = int(time.time() * 1000)
    for index in range(0, len(ids), 50):
        part = ids[index : index + 50]
        await session.execute(
            Workout.__table__.update()
            .where(
                Workout.id.in_(part),
                Workout.user_id == user_id,
                Workout.deleted_at.is_(None),
            )
            .values(deleted_at=now, updated_at=now)
        )


async def _apply_set_deletions(session: AsyncSession, ids: list[str]) -> None:
    if not ids:
        return
    now = int(time.time() * 1000)
    for index in range(0, len(ids), 50):
        part = ids[index : index + 50]
        await session.execute(
            SetEntry.__table__.update()
            .where(SetEntry.id.in_(part), SetEntry.deleted_at.is_(None))
            .values(deleted_at=now, updated_at=now)
        )


async def _apply_exercise_deletions(
    session: AsyncSession, user_id: str, ids: list[str] | None
) -> None:
    if not ids:
        return
    for index in range(0, len(list(dict.fromkeys(ids))), 50):
        part = ids[index : index + 50]
        rows = (
            await session.execute(
                select(Exercise).where(
                    Exercise.id.in_(part), Exercise.owner_id == user_id
                )
            )
        ).scalars().all()
        for row in rows:
            if not row.is_active:
                continue
            row.is_active = False
            row.updated_at = int(time.time() * 1000)


async def sync_all(
    session: AsyncSession, user_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    await get_user_profile(session, user_id)
    incoming_workouts = [
        normalize_incoming_workout(item) for item in (payload.get("workouts") or [])
    ]
    seen_workout_ids: set[str] = set()
    for bundle in incoming_workouts:
        workout_id = bundle["workout"]["id"]
        if workout_id in seen_workout_ids:
            raise ToolError(
                "INVALID_INPUT",
                f"Workout {workout_id} appears twice in the request; send it as a single bundle.",
            )
        seen_workout_ids.add(workout_id)

    workout_ids = [bundle["workout"]["id"] for bundle in incoming_workouts]
    existing_rows: list[Workout] = []
    for index in range(0, len(workout_ids), 50):
        part = workout_ids[index : index + 50]
        existing_rows.extend(
            (
                await session.execute(select(Workout).where(Workout.id.in_(part)))
            ).scalars().all()
        )
    foreign = [row for row in existing_rows if row.user_id != user_id]
    if foreign:
        raise ToolError(
            "WORKOUT_ID_CONFLICT",
            f"Workout {foreign[0].id} already belongs to another user.",
            hint="Importing another user's workout is not allowed. Change the id or clear local data.",
        )

    deleted_workout_ids = list(dict.fromkeys(payload.get("deletedWorkoutIds") or []))
    deletion_rows: list[Workout] = []
    for index in range(0, len(deleted_workout_ids), 50):
        part = deleted_workout_ids[index : index + 50]
        deletion_rows.extend(
            (await session.execute(select(Workout).where(Workout.id.in_(part))))
            .scalars()
            .all()
        )
    foreign_deletion = [row for row in deletion_rows if row.user_id != user_id]
    if foreign_deletion:
        raise ToolError(
            "WORKOUT_ID_CONFLICT",
            f"Workout {foreign_deletion[0].id} already belongs to another user.",
            hint="Deleting another user's workouts is not allowed.",
        )

    deleted_set_ids = list(dict.fromkeys(payload.get("deletedSetIds") or []))
    set_deletion_rows = []
    for index in range(0, len(deleted_set_ids), 50):
        part = deleted_set_ids[index : index + 50]
        set_deletion_rows.extend(
            (
                await session.execute(
                    select(SetEntry.id, Workout.user_id)
                    .join(Workout, SetEntry.workout_id == Workout.id)
                    .where(SetEntry.id.in_(part))
                )
            ).all()
        )
    foreign_set_deletion = [
        row for row in set_deletion_rows if row.user_id != user_id
    ]
    if foreign_set_deletion:
        raise ToolError(
            "SET_ID_CONFLICT",
            f"Set {foreign_set_deletion[0].id} belongs to another user's workout.",
            hint="Deleting another user's sets is not allowed.",
        )

    await _apply_workout_deletions(session, user_id, deleted_workout_ids)
    await _apply_set_deletions(session, deleted_set_ids)
    deleted_set_id_set = set(deleted_set_ids)

    deleted_workout_id_set = set(deleted_workout_ids)
    already_deleted = {row.id for row in existing_rows if row.deleted_at is not None}
    active_incoming_workouts = [
        bundle
        for bundle in incoming_workouts
        if bundle["workout"]["id"] not in deleted_workout_id_set
        and bundle["workout"]["id"] not in already_deleted
    ]

    remap = await merge_custom_exercises(session, user_id, payload.get("customExercises") or [])
    existing_by_id = {row.id: row for row in existing_rows}

    all_exercise_ids = set()
    for bundle in active_incoming_workouts:
        for item in bundle["exercises"]:
            all_exercise_ids.add(remap.get(item["exerciseId"], item["exerciseId"]))
    known_ids: set[str] = set()
    all_exercise_ids_list = list(all_exercise_ids)
    for index in range(0, len(all_exercise_ids_list), 50):
        part = all_exercise_ids_list[index : index + 50]
        known_ids.update(
            (await session.execute(select(Exercise.id).where(Exercise.id.in_(part))))
            .scalars()
            .all()
        )
    missing = [exercise_id for exercise_id in all_exercise_ids if exercise_id not in known_ids]
    if missing:
        raise ToolError(
            "INVALID_INPUT",
            f"Unknown exercises: {', '.join(missing[:10])}. Pass them in customExercises.",
        )

    incoming_set_ids = list(
        dict.fromkeys(
            set_value["id"]
            for bundle in active_incoming_workouts
            for item in bundle["exercises"]
            for set_value in item["sets"]
        )
    )
    existing_set_rows = []
    for index in range(0, len(incoming_set_ids), 50):
        part = incoming_set_ids[index : index + 50]
        existing_set_rows.extend(
            (
                await session.execute(
                    select(SetEntry, Workout.user_id)
                    .join(Workout, SetEntry.workout_id == Workout.id)
                    .where(SetEntry.id.in_(part))
                )
            ).all()
        )
    existing_set_by_id = {row[0].id: row[0] for row in existing_set_rows}
    set_owner_by_id = {row[0].id: row[1] for row in existing_set_rows}

    incoming_entry_ids = list(
        dict.fromkeys(
            item["id"]
            for bundle in active_incoming_workouts
            for item in bundle["exercises"]
            if isinstance(item.get("id"), str) and item["id"]
        )
    )
    known_entry_ids: set[str] = set()
    for index in range(0, len(incoming_entry_ids), 50):
        part = incoming_entry_ids[index : index + 50]
        known_entry_ids.update(
            (
                await session.execute(
                    select(WorkoutExercise.id).where(WorkoutExercise.id.in_(part))
                )
            )
            .scalars()
            .all()
        )

    now = int(time.time() * 1000)
    for bundle in active_incoming_workouts:
        incoming = bundle["workout"]
        existing = existing_by_id.get(incoming["id"])
        workout_id = incoming["id"]
        work_ref = existing
        if existing is None:
            workout_row = {
                "id": incoming["id"],
                "user_id": user_id,
                "date": incoming["date"],
                "start_time": incoming.get("startTime"),
                "end_time": incoming.get("endTime"),
                "note": merge_notes(None, incoming.get("note")),
                "created_at": incoming.get("createdAt") or now,
                "updated_at": incoming.get("updatedAt") or now,
                "deleted_at": None,
                "source": "web",
            }
            await insert_ignore(session, Workout, workout_row)
            work_ref = Workout(**workout_row)
            existing_by_id[workout_id] = work_ref
        else:
            incoming_updated = incoming.get("updatedAt")
            incoming_is_newer = incoming_updated is None or incoming_updated > (
                existing.updated_at or 0
            )
            date = incoming["date"] if incoming_is_newer else existing.date
            start_time = (
                incoming.get("startTime") if incoming_is_newer else existing.start_time
            )
            end_time = incoming.get("endTime") if incoming_is_newer else existing.end_time
            note = merge_notes(existing.note, incoming.get("note"))
            changed = (
                note != existing.note
                or date != existing.date
                or start_time != existing.start_time
                or end_time != existing.end_time
            )
            if changed:
                existing.date = date
                existing.note = note
                existing.start_time = start_time
                existing.end_time = end_time
                existing.updated_at = now

        existing_entries = (
            await session.execute(
                select(WorkoutExercise).where(
                    WorkoutExercise.workout_id == workout_id
                )
            )
        ).scalars().all()
        entry_by_exercise = {entry.exercise_id: entry for entry in existing_entries}
        next_entry_position = max(
            (entry.position for entry in existing_entries), default=0
        )
        new_entry_values = []
        for item in bundle["exercises"]:
            exercise_id = remap.get(item["exerciseId"], item["exerciseId"])
            if exercise_id not in entry_by_exercise:
                next_entry_position += 1
                candidate_id = item.get("id")
                entry_id = (
                    candidate_id
                    if candidate_id and candidate_id not in known_entry_ids
                    else str(uuid.uuid4())
                )
                known_entry_ids.add(entry_id)
                value = {
                    "id": entry_id,
                    "workout_id": workout_id,
                    "exercise_id": exercise_id,
                    "position": item["position"]
                    if item.get("position") is not None
                    else next_entry_position,
                    "created_at": now,
                    "updated_at": now,
                }
                new_entry_values.append(value)
                entry_by_exercise[exercise_id] = WorkoutExercise(**value)
        for value in new_entry_values:
            await insert_ignore(session, WorkoutExercise, value)

        all_sets = (
            await session.execute(
                select(SetEntry).where(SetEntry.workout_id == workout_id)
            )
        ).scalars().all()
        sets_by_exercise: dict[str, list[SetEntry]] = {}
        for item in all_sets:
            sets_by_exercise.setdefault(item.exercise_id, []).append(item)

        new_set_values = []
        for item in bundle["exercises"]:
            exercise_id = remap.get(item["exerciseId"], item["exerciseId"])
            exercise_sets = list(sets_by_exercise.get(exercise_id, []))
            next_position = max((set_value.position for set_value in exercise_sets), default=0)
            for set_value in item["sets"]:
                if set_value["id"] in deleted_set_id_set:
                    continue
                existing_set = existing_set_by_id.get(set_value["id"])
                if existing_set is not None and existing_set.deleted_at is not None:
                    continue
                if (
                    existing_set is not None
                    and set_owner_by_id.get(set_value["id"]) == user_id
                    and existing_set.workout_id == workout_id
                    and existing_set.exercise_id == exercise_id
                ):
                    same_position = set_value.get("position") in (
                        None,
                        existing_set.position,
                    )
                    if (
                        existing_set.weight_kg == set_value["weight"]
                        and existing_set.reps == set_value["reps"]
                        and same_position
                    ):
                        continue
                    can_apply = set_value.get("updatedAt") is None or set_value.get(
                        "updatedAt"
                    ) >= (existing_set.updated_at or 0)
                    if can_apply:
                        existing_set.position = (
                            set_value["position"]
                            if set_value.get("position") is not None
                            else existing_set.position
                        )
                        existing_set.weight_kg = set_value["weight"]
                        existing_set.reps = set_value["reps"]
                        existing_set.updated_at = set_value.get("updatedAt") or now
                    continue
                if existing_set is not None:
                    next_position += 1
                    new_set_values.append(
                        {
                            "id": deterministic_id(
                                "set",
                                user_id,
                                workout_id,
                                set_value["id"],
                                js_number_string(set_value["weight"]),
                                js_number_string(set_value["reps"]),
                            ),
                            "workout_id": workout_id,
                            "exercise_id": exercise_id,
                            "position": next_position,
                            "weight_kg": set_value["weight"],
                            "reps": set_value["reps"],
                            "created_at": set_value.get("createdAt") or now,
                            "updated_at": set_value.get("updatedAt") or now,
                            "deleted_at": None,
                        }
                    )
                    continue
                next_position += 1
                new_set_values.append(
                    {
                        "id": set_value["id"],
                        "workout_id": workout_id,
                        "exercise_id": exercise_id,
                        "position": set_value["position"]
                        if set_value.get("position") is not None
                        else next_position,
                        "weight_kg": set_value["weight"],
                        "reps": set_value["reps"],
                        "created_at": set_value.get("createdAt") or now,
                        "updated_at": set_value.get("updatedAt") or now,
                        "deleted_at": None,
                    }
                )
        for value in new_set_values:
            await insert_ignore(session, SetEntry, value)

    await _apply_exercise_deletions(session, user_id, payload.get("deletedExerciseIds"))
    await session.flush()
    session.expire_all()
    return await get_full_sync_state(session, user_id)


async def get_full_sync_state(session: AsyncSession, user_id: str) -> dict[str, Any]:
    workout_rows = (
        await session.execute(
            select(Workout)
            .where(Workout.user_id == user_id)
            .order_by(Workout.date, Workout.created_at)
        )
    ).scalars().all()
    custom_rows = (
        await session.execute(
            select(Exercise)
            .where(Exercise.owner_id == user_id, Exercise.is_custom.is_(True))
            .order_by(Exercise.created_at)
        )
    ).scalars().all()
    bundles = await assemble_bundles(session, user_id, list(workout_rows), include_deleted=True)
    custom_ids = [row.id for row in custom_rows]
    secondary = await load_secondary_groups(session, custom_ids)
    custom_refs = await load_exercise_rows(session, custom_ids, user_id)
    custom_exercises = []
    for row in custom_rows:
        ref_row = custom_refs.get(row.id)
        ref = (
            to_exercise_ref(ref_row, secondary.get(row.id, [])) if ref_row else None
        )
        value = {
            "id": row.id,
            "source": "custom",
            "name": row.name_en,
            "nameRu": row.name_ru,
            "category": row.category_id,
            "equipment": row.equipment_id,
            "target": row.target_id or "",
            "muscleGroup": row.primary_muscle_group_id,
            "secondaryMuscles": [
                item["id"] for item in secondary.get(row.id, [])
            ],
            "instructionStepsRu": json.loads(row.instructions_ru) if row.instructions_ru else [],
            "isActive": row.is_active,
            "searchText": row.search_text,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
            "exerciseRef": ref
            or {
                "id": row.id,
                "name_ru": row.name_ru,
                "name_en": row.name_en,
                "primary_muscle_group": {
                    "id": row.primary_muscle_group_id,
                    "label_ru": row.primary_muscle_group_id,
                },
                "secondary_muscle_groups": [],
                "equipment": {
                    "id": row.equipment_id,
                    "label_ru": row.equipment_id,
                    "kind": "other",
                },
                "category": {"id": row.category_id, "label_ru": row.category_id},
                "target": (
                    {"id": row.target_id, "label_ru": row.target_id}
                    if row.target_id
                    else None
                ),
            },
        }
        if row.dataset_id:
            value["datasetId"] = row.dataset_id
        if row.media_url:
            value["mediaUrl"] = row.media_url
        if row.attribution:
            value["attribution"] = row.attribution
        custom_exercises.append(value)
    return {"workouts": bundles, "customExercises": custom_exercises, "syncedAt": int(time.time() * 1000)}


async def get_sync_state(session: AsyncSession, user_id: str) -> dict[str, Any]:
    return await get_full_sync_state(session, user_id)
