from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import and_, asc, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ToolError
from ..models import (
    Equipment,
    Exercise,
    MuscleGroup,
    SetEntry,
    UserProfile,
    Workout,
    WorkoutExercise,
)
from ..timeutils import (
    is_date_key,
    shift_date_key,
    start_of_week_key,
    today_key,
    valid_timezone,
    week_range,
)
from .exercises import (
    load_exercise_refs,
    resolve_exercise,
)


async def get_user_profile(session: AsyncSession, user_id: str) -> dict[str, Any]:
    row = await session.get(UserProfile, user_id)
    if row:
        return {
            "userId": row.user_id,
            "timezone": row.timezone,
            "units": row.units,
            "experience": row.experience,
            "mode": row.mode,
            "daysPerWeek": row.days_per_week,
            "focusGroups": json.loads(row.focus_groups),
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        }
    now = int(__import__("time").time() * 1000)
    row = UserProfile(
        user_id=user_id,
        timezone="Europe/Moscow",
        units="metric",
        experience="intermediate",
        mode="growth",
        days_per_week=4,
        focus_groups="[]",
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    return {
        "userId": user_id,
        "timezone": row.timezone,
        "units": row.units,
        "experience": row.experience,
        "mode": row.mode,
        "daysPerWeek": row.days_per_week,
        "focusGroups": [],
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }


async def update_profile(session: AsyncSession, user_id: str, patch: dict[str, Any]) -> dict:
    current = await get_user_profile(session, user_id)
    timezone = patch.get("timezone") or current["timezone"]
    if timezone and not valid_timezone(timezone):
        raise ToolError("INVALID_INPUT", f"Unknown timezone: {timezone}")
    experience = patch.get("experience") or current["experience"]
    if experience not in ("beginner", "intermediate", "advanced"):
        raise ToolError("INVALID_INPUT", "experience: beginner | intermediate | advanced")
    mode = patch.get("mode") or current["mode"]
    if mode not in ("growth", "maintain"):
        raise ToolError("INVALID_INPUT", "mode: growth | maintain")
    days = patch.get("days_per_week")
    if days is None:
        days = current["daysPerWeek"]
    if not isinstance(days, int) or isinstance(days, bool) or days < 2 or days > 6:
        raise ToolError("INVALID_INPUT", "days_per_week: integer from 2 to 6")
    focus = patch.get("focus_groups")
    if focus is None:
        focus = current["focusGroups"]
    if len(focus) > 3:
        raise ToolError("INVALID_INPUT", "focus_groups: at most 3 groups")
    known_ids = set(
        (await session.execute(select(MuscleGroup.id))).scalars().all()
    )
    for group_id in focus:
        if group_id not in known_ids:
            raise ToolError("INVALID_INPUT", f"Unknown group: {group_id}")
    row = await session.get(UserProfile, user_id)
    now = int(__import__("time").time() * 1000)
    row.timezone = timezone
    row.units = patch.get("units") or current["units"]
    row.experience = experience
    row.mode = mode
    row.days_per_week = days
    row.focus_groups = json.dumps(focus)
    row.updated_at = now
    await session.flush()
    return await get_user_profile(session, user_id)


async def assemble_bundles(
    session: AsyncSession,
    user_id: str,
    workout_rows: list[Workout],
    *,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    if not workout_rows:
        return []
    ids = [row.id for row in workout_rows]
    entry_rows: list[WorkoutExercise] = []
    set_rows: list[SetEntry] = []
    for index in range(0, len(ids), 50):
        part = ids[index : index + 50]
        entry_rows.extend(
            (
                await session.execute(
                    select(WorkoutExercise)
                    .where(WorkoutExercise.workout_id.in_(part))
                    .order_by(WorkoutExercise.position)
                )
            )
            .scalars()
            .all()
        )
        statement = select(SetEntry).where(SetEntry.workout_id.in_(part))
        if not include_deleted:
            statement = statement.where(SetEntry.deleted_at.is_(None))
        set_rows.extend(
            (await session.execute(statement.order_by(SetEntry.position))).scalars().all()
        )
    exercise_ids = list(
        dict.fromkeys(
            [row.exercise_id for row in entry_rows] + [row.exercise_id for row in set_rows]
        )
    )
    refs = await load_exercise_refs(session, exercise_ids, user_id)

    entries_by_workout: dict[str, list[WorkoutExercise]] = {}
    for row in entry_rows:
        entries_by_workout.setdefault(row.workout_id, []).append(row)
    sets_by_workout: dict[str, list[SetEntry]] = {}
    for row in set_rows:
        sets_by_workout.setdefault(row.workout_id, []).append(row)

    bundles = []
    for workout in workout_rows:
        entries = entries_by_workout.get(workout.id, [])
        bundle_exercises = []
        for entry in entries:
            ref = refs.get(entry.exercise_id) or {
                "id": entry.exercise_id,
                "name_ru": entry.exercise_id,
                "name_en": entry.exercise_id,
                "primary_muscle_group": {"id": "unknown", "label_ru": "Неизвестно"},
                "secondary_muscle_groups": [],
                "equipment": {"id": "unknown", "label_ru": "Неизвестно", "kind": "other"},
                "category": {"id": "unknown", "label_ru": "Неизвестно"},
                "target": None,
            }
            exercise_sets = [
                item
                for item in sets_by_workout.get(workout.id, [])
                if item.exercise_id == entry.exercise_id
            ]
            bundle_exercises.append(
                {
                    "id": entry.id,
                    "exerciseId": entry.exercise_id,
                    "position": entry.position,
                    "exercise": ref,
                    "volume": sum(item.weight_kg * item.reps for item in exercise_sets),
                    "sets": [
                        {
                            "id": item.id,
                            "position": item.position,
                            "weight": item.weight_kg,
                            "reps": item.reps,
                            "createdAt": item.created_at,
                            "updatedAt": item.updated_at,
                            "deletedAt": item.deleted_at,
                        }
                        for item in exercise_sets
                    ],
                }
            )
        bundles.append(
            {
                "workout": {
                    "id": workout.id,
                    "date": workout.date,
                    "startTime": workout.start_time,
                    "endTime": workout.end_time,
                    "note": workout.note,
                    "createdAt": workout.created_at,
                    "updatedAt": workout.updated_at,
                    "deletedAt": workout.deleted_at,
                    "source": workout.source,
                },
                "exercises": bundle_exercises,
            }
        )
    return bundles


async def get_workout(
    session: AsyncSession, user_id: str, query: dict[str, Any]
) -> dict[str, Any]:
    conditions = [Workout.user_id == user_id, Workout.deleted_at.is_(None)]
    if query.get("id"):
        conditions.append(Workout.id == query["id"])
    if query.get("date"):
        if not is_date_key(query["date"]):
            raise ToolError("INVALID_INPUT", "date: YYYY-MM-DD")
        conditions.append(Workout.date == query["date"])
    row = (
        await session.execute(
            select(Workout)
            .where(and_(*conditions))
            .order_by(desc(Workout.date), desc(Workout.start_time), desc(Workout.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        raise ToolError(
            "WORKOUT_NOT_FOUND",
            "Workout not found",
            hint="Check the date or id; list_workouts has the list.",
        )
    bundles = await assemble_bundles(session, user_id, [row])
    return bundles[0]


async def list_workouts(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    limit = min(max(int(input_data.get("limit") or 20), 1), 100)
    conditions = [Workout.user_id == user_id, Workout.deleted_at.is_(None)]
    if input_data.get("from"):
        if not is_date_key(input_data["from"]):
            raise ToolError("INVALID_INPUT", "from: YYYY-MM-DD")
        conditions.append(Workout.date >= input_data["from"])
    if input_data.get("to"):
        if not is_date_key(input_data["to"]):
            raise ToolError("INVALID_INPUT", "to: YYYY-MM-DD")
        conditions.append(Workout.date <= input_data["to"])
    rows = (
        await session.execute(
            select(Workout)
            .where(and_(*conditions))
            .order_by(desc(Workout.date), desc(Workout.start_time), desc(Workout.created_at))
            .limit(limit + 1)
        )
    ).scalars().all()
    has_more = len(rows) > limit
    bundles = await assemble_bundles(session, user_id, list(rows[:limit]))
    return {
        "ok": True,
        "items": [
            {
                "id": bundle["workout"]["id"],
                "date": bundle["workout"]["date"],
                "start_time": bundle["workout"]["startTime"],
                "end_time": bundle["workout"]["endTime"],
                "note": bundle["workout"]["note"],
                "exercises": [item["exercise"] for item in bundle["exercises"]],
                "set_count": sum(len(item["sets"]) for item in bundle["exercises"]),
                "volume": sum(
                    set_item["weight"] * set_item["reps"]
                    for item in bundle["exercises"]
                    for set_item in item["sets"]
                ),
            }
            for bundle in bundles
        ],
        "has_more": has_more,
    }


async def get_exercise_history(
    session: AsyncSession, user_id: str, exercise_input: str, limit: int = 10
) -> dict[str, Any]:
    resolved = await resolve_exercise(session, user_id, exercise_input)
    exercise_id = resolved["row"].id
    rows = (
        await session.execute(
            select(
                SetEntry.id,
                SetEntry.workout_id,
                Workout.date,
                Workout.start_time,
                SetEntry.weight_kg,
                SetEntry.reps,
                SetEntry.position,
            )
            .join(Workout, SetEntry.workout_id == Workout.id)
            .where(
                Workout.user_id == user_id,
                Workout.deleted_at.is_(None),
                SetEntry.exercise_id == exercise_id,
                SetEntry.deleted_at.is_(None),
            )
            .order_by(desc(Workout.date), asc(SetEntry.position))
        )
    ).all()
    by_workout: dict[str, list] = {}
    for row in rows:
        by_workout.setdefault(row.workout_id, []).append(row)
    sessions = []
    for workout_id, workout_sets in by_workout.items():
        sorted_sets = sorted(workout_sets, key=lambda item: item.position)
        top = sorted(
            sorted_sets, key=lambda item: (-item.weight_kg, -item.reps)
        )[0]
        sessions.append(
            {
                "workout_id": workout_id,
                "date": sorted_sets[0].date,
                "start_time": sorted_sets[0].start_time,
                "sets": [
                    {"id": item.id, "weight": item.weight_kg, "reps": item.reps}
                    for item in sorted_sets
                ],
                "volume": sum(item.weight_kg * item.reps for item in sorted_sets),
                "top_set": {"weight": top.weight_kg, "reps": top.reps},
            }
        )
    sessions.sort(key=lambda item: item["date"], reverse=True)
    sessions = sessions[: min(max(limit, 1), 50)]
    return {
        "ok": True,
        "exercise": resolved["ref"],
        "stats": {
            "pr": max((item.weight_kg for item in rows), default=0),
            "pr_reps": max((item.reps for item in rows), default=0),
            "e1rm": round(
                max(
                    (item.weight_kg * (1 + item.reps / 30) for item in rows),
                    default=0,
                )
                * 10
            )
            / 10,
            "total_workouts": len(by_workout),
            "total_sets": len(rows),
            "total_volume": sum(item.weight_kg * item.reps for item in rows),
        },
        "sessions": sessions,
    }


async def get_week_summary(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    profile = await get_user_profile(session, user_id)
    dates = week_range(profile["timezone"], input_data.get("from"), input_data.get("to"))
    conditions = [
        Workout.user_id == user_id,
        Workout.deleted_at.is_(None),
        SetEntry.deleted_at.is_(None),
        Workout.date >= dates["from"],
        Workout.date <= dates["to"],
    ]
    total_rows = (
        await session.execute(
            select(
                func.count(func.distinct(Workout.id)),
                func.count(SetEntry.id),
                func.coalesce(func.sum(SetEntry.weight_kg * SetEntry.reps), 0),
            )
            .select_from(Workout)
            .outerjoin(SetEntry, SetEntry.workout_id == Workout.id)
            .where(and_(*conditions))
        )
    ).one()
    group_rows = (
        await session.execute(
            select(
                MuscleGroup.id,
                MuscleGroup.label_ru,
                func.count(SetEntry.id),
                func.coalesce(func.sum(SetEntry.weight_kg * SetEntry.reps), 0),
            )
            .select_from(SetEntry)
            .join(Workout, SetEntry.workout_id == Workout.id)
            .join(Exercise, SetEntry.exercise_id == Exercise.id)
            .join(MuscleGroup, Exercise.primary_muscle_group_id == MuscleGroup.id)
            .where(and_(*conditions))
            .group_by(MuscleGroup.id, MuscleGroup.label_ru, MuscleGroup.sort_order)
            .order_by(MuscleGroup.sort_order)
        )
    ).all()
    equipment_rows = (
        await session.execute(
            select(
                Equipment.id,
                Equipment.label_ru,
                func.count(SetEntry.id),
                func.coalesce(func.sum(SetEntry.weight_kg * SetEntry.reps), 0),
            )
            .select_from(SetEntry)
            .join(Workout, SetEntry.workout_id == Workout.id)
            .join(Exercise, SetEntry.exercise_id == Exercise.id)
            .join(Equipment, Exercise.equipment_id == Equipment.id)
            .where(and_(*conditions))
            .group_by(Equipment.id, Equipment.label_ru, Equipment.sort_order)
            .order_by(Equipment.sort_order)
        )
    ).all()
    return {
        "ok": True,
        "from": dates["from"],
        "to": dates["to"],
        "timezone": profile["timezone"],
        "workouts": int(total_rows[0]),
        "sets": int(total_rows[1]),
        "volume": float(total_rows[2]),
        "by_muscle_group": [
            {
                "id": row.id,
                "label_ru": row.label_ru,
                "sets": int(row[2]),
                "volume": float(row[3]),
            }
            for row in group_rows
        ],
        "by_equipment": [
            {
                "id": row.id,
                "label_ru": row.label_ru,
                "sets": int(row[2]),
                "volume": float(row[3]),
            }
            for row in equipment_rows
        ],
    }


async def _week_totals(
    session: AsyncSession, user_id: str, from_key: str, to_key: str
) -> dict[str, float]:
    row = (
        await session.execute(
            select(
                func.count(func.distinct(Workout.id)),
                func.count(SetEntry.id),
                func.coalesce(func.sum(SetEntry.weight_kg * SetEntry.reps), 0),
            )
            .select_from(Workout)
            .outerjoin(SetEntry, SetEntry.workout_id == Workout.id)
            .where(
                Workout.user_id == user_id,
                Workout.deleted_at.is_(None),
                SetEntry.deleted_at.is_(None),
                Workout.date >= from_key,
                Workout.date <= to_key,
            )
        )
    ).one()
    return {"workouts": int(row[0]), "sets": int(row[1]), "volume": float(row[2])}


async def get_context(session: AsyncSession, user_id: str) -> dict[str, Any]:
    profile = await get_user_profile(session, user_id)
    today = today_key(profile["timezone"])
    week_start = start_of_week_key(today)
    previous_start = shift_date_key(week_start, -7)
    previous_end = shift_date_key(week_start, -1)
    current = await _week_totals(session, user_id, week_start, today)
    previous = await _week_totals(session, user_id, previous_start, previous_end)
    latest_rows = (
        await session.execute(
            select(Workout)
            .where(Workout.user_id == user_id, Workout.deleted_at.is_(None))
            .order_by(desc(Workout.date), desc(Workout.start_time), desc(Workout.created_at))
            .limit(1)
        )
    ).scalars().all()
    latest = (
        (await assemble_bundles(session, user_id, latest_rows))[0] if latest_rows else None
    )
    return {
        "ok": True,
        "profile": {
            "timezone": profile["timezone"],
            "units": profile["units"],
            "experience": profile["experience"],
            "mode": profile["mode"],
            "days_per_week": profile["daysPerWeek"],
            "focus_groups": profile["focusGroups"],
        },
        "today": today,
        "week": {
            "from": week_start,
            "to": today,
            **current,
            "delta_volume": current["volume"] - previous["volume"],
            "delta_sets": current["sets"] - previous["sets"],
            "delta_workouts": current["workouts"] - previous["workouts"],
        },
        "last_workout": latest,
        "usage_hint": (
            "To search exercises, call get_exercise_facets first; the date is already "
            "in the user's timezone."
        ),
    }


def validate_weight(weight: float) -> None:
    if not isinstance(weight, (int, float)) or isinstance(weight, bool):
        raise ToolError("INVALID_INPUT", "Weight must be a number from 0 to 500 kg.")
    if not (weight >= 0 and weight <= 500):
        raise ToolError("INVALID_INPUT", "Weight must be a number from 0 to 500 kg.")


def validate_reps(reps: int) -> None:
    if not isinstance(reps, int) or isinstance(reps, bool) or reps < 1 or reps > 100:
        raise ToolError("INVALID_INPUT", "Reps must be an integer from 1 to 100.")


def validate_set(value: dict[str, Any]) -> None:
    validate_weight(value.get("weight"))
    validate_reps(value.get("reps"))


async def log_workout(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    profile = await get_user_profile(session, user_id)
    date = input_data.get("date") or today_key(profile["timezone"])
    if not is_date_key(date):
        raise ToolError("INVALID_INPUT", "date: YYYY-MM-DD")
    exercises = input_data.get("exercises") or []
    if not exercises:
        raise ToolError("INVALID_INPUT", "Add at least one exercise.")

    merged: dict[str, dict[str, Any]] = {}
    for item in exercises:
        exercise = await resolve_exercise(session, user_id, item.get("exercise") or "")
        for set_value in item.get("sets") or []:
            validate_set(set_value)
        entry = merged.get(exercise["row"].id)
        if entry:
            entry["sets"].extend(item.get("sets") or [])
        else:
            merged[exercise["row"].id] = {
                "exerciseId": exercise["row"].id,
                "ref": exercise["ref"],
                "sets": list(item.get("sets") or []),
            }
    resolved = list(merged.values())

    now = int(__import__("time").time() * 1000)
    workout_id = str(uuid.uuid4())
    workout = Workout(
        id=workout_id,
        user_id=user_id,
        date=date,
        start_time=None,
        end_time=None,
        note=input_data.get("note"),
        created_at=now,
        updated_at=now,
        deleted_at=None,
        source="mcp",
    )
    session.add(workout)
    await session.flush()
    for index, item in enumerate(resolved, 1):
        session.add(
            WorkoutExercise(
                id=str(uuid.uuid4()),
                workout_id=workout_id,
                exercise_id=item["exerciseId"],
                position=index,
                created_at=now,
                updated_at=now,
            )
        )
        for position, set_value in enumerate(item["sets"], 1):
            session.add(
                SetEntry(
                    id=str(uuid.uuid4()),
                    workout_id=workout_id,
                    exercise_id=item["exerciseId"],
                    position=position,
                    weight_kg=set_value["weight"],
                    reps=set_value["reps"],
                    created_at=now,
                    updated_at=now,
                    deleted_at=None,
                )
            )
    await session.flush()
    bundles = await assemble_bundles(session, user_id, [workout])
    return {
        "ok": True,
        "duplicate": False,
        "workout": bundles[0],
        "resolved_date": date,
        "exercises": [item["ref"] for item in resolved],
    }


async def append_sets(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    workout = (
        await session.execute(
            select(Workout)
            .where(
                Workout.id == input_data["workout_id"],
                Workout.user_id == user_id,
                Workout.deleted_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if workout is None:
        raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
    resolved = await resolve_exercise(session, user_id, input_data.get("exercise") or "")
    sets = input_data.get("sets") or []
    if not sets:
        raise ToolError("INVALID_INPUT", "At least one set is required.")
    for set_value in sets:
        validate_set(set_value)

    existing_entries = (
        await session.execute(
            select(WorkoutExercise).where(WorkoutExercise.workout_id == workout.id)
        )
    ).scalars().all()
    entry = next(
        (item for item in existing_entries if item.exercise_id == resolved["row"].id), None
    )
    now = int(__import__("time").time() * 1000)
    if entry is None:
        session.add(
            WorkoutExercise(
                id=str(uuid.uuid4()),
                workout_id=workout.id,
                exercise_id=resolved["row"].id,
                position=len(existing_entries) + 1,
                created_at=now,
                updated_at=now,
            )
        )
    existing_sets = (
        await session.execute(
            select(SetEntry).where(
                SetEntry.workout_id == workout.id,
                SetEntry.exercise_id == resolved["row"].id,
                SetEntry.deleted_at.is_(None),
            )
        )
    ).scalars().all()
    start = max((item.position for item in existing_sets), default=0)
    for index, set_value in enumerate(sets, 1):
        session.add(
            SetEntry(
                id=str(uuid.uuid4()),
                workout_id=workout.id,
                exercise_id=resolved["row"].id,
                position=start + index,
                weight_kg=set_value["weight"],
                reps=set_value["reps"],
                created_at=now,
                updated_at=now,
                deleted_at=None,
            )
        )
    workout.updated_at = now
    await session.flush()
    bundles = await assemble_bundles(session, user_id, [workout])
    return {
        "ok": True,
        "duplicate": False,
        "workout": bundles[0],
        "exercise": resolved["ref"],
    }


async def find_set_for_user(
    session: AsyncSession, user_id: str, set_id: str
) -> tuple[SetEntry, Workout] | None:
    row = (
        await session.execute(
            select(SetEntry, Workout)
            .join(Workout, SetEntry.workout_id == Workout.id)
            .where(
                SetEntry.id == set_id,
                Workout.user_id == user_id,
                Workout.deleted_at.is_(None),
                SetEntry.deleted_at.is_(None),
            )
            .limit(1)
        )
    ).first()
    return (row[0], row[1]) if row else None


async def update_set(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    found = await find_set_for_user(session, user_id, input_data["set_id"])
    if found is None:
        raise ToolError("SET_NOT_FOUND", "Set not found.")
    entry, workout = found
    if input_data.get("weight") is None and input_data.get("reps") is None:
        raise ToolError("INVALID_INPUT", "Provide weight and/or reps.")
    if input_data.get("weight") is not None:
        validate_weight(input_data["weight"])
    if input_data.get("reps") is not None:
        validate_reps(input_data["reps"])
    before = {"weight": entry.weight_kg, "reps": entry.reps}
    now = int(__import__("time").time() * 1000)
    entry.weight_kg = input_data.get("weight", entry.weight_kg)
    entry.reps = input_data.get("reps", entry.reps)
    entry.updated_at = now
    workout.updated_at = now
    await session.flush()
    refs = await load_exercise_refs(session, [entry.exercise_id], user_id)
    return {
        "ok": True,
        "set": {
            "id": entry.id,
            "workout_id": entry.workout_id,
            "weight": entry.weight_kg,
            "reps": entry.reps,
            "position": entry.position,
        },
        "exercise": refs.get(entry.exercise_id),
        "before": before,
    }


async def delete_set(session: AsyncSession, user_id: str, set_id: str) -> dict[str, Any]:
    found = await find_set_for_user(session, user_id, set_id)
    if found is None:
        raise ToolError("SET_NOT_FOUND", "Set not found.")
    entry, workout = found
    now = int(__import__("time").time() * 1000)
    entry.deleted_at = now
    entry.updated_at = now
    workout.updated_at = now
    await session.flush()
    refs = await load_exercise_refs(session, [entry.exercise_id], user_id)
    return {
        "ok": True,
        "deleted_set_id": set_id,
        "workout_id": workout.id,
        "exercise": refs.get(entry.exercise_id),
        "deleted_at": now,
    }


async def soft_delete_workout(
    session: AsyncSession, user_id: str, workout_id: str
) -> dict[str, Any]:
    workout = (
        await session.execute(
            select(Workout)
            .where(
                Workout.id == workout_id,
                Workout.user_id == user_id,
                Workout.deleted_at.is_(None),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if workout is None:
        raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
    now = int(__import__("time").time() * 1000)
    workout.deleted_at = now
    workout.updated_at = now
    await session.flush()
    bundle = (await assemble_bundles(session, user_id, [workout]))[0]
    return {"workout": bundle, "deleted_at": now}


async def workout_snapshot(
    session: AsyncSession, user_id: str, workout_id: str
) -> dict[str, Any] | None:
    rows = (
        await session.execute(
            select(Workout).where(Workout.id == workout_id, Workout.user_id == user_id).limit(1)
        )
    ).scalars().all()
    if not rows:
        return None
    bundles = await assemble_bundles(session, user_id, rows, include_deleted=True)
    return bundles[0] if bundles else None
