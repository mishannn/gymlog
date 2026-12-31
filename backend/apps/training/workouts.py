"""Workout, set, history, personal record, summary and profile service.

Ported from internal/workouts/{workouts,profile}.go with the same response
shapes, ownership rules, epoch-ms timestamps and undo/audit snapshots.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from django.db import connection, transaction
from django.db.models import Q

from apps.common.errors import ToolError

from .exercises import (
    exercise_snapshot_from_row,
    load_exercise_refs,
    load_exercise_snapshots,
    load_facets,
    load_secondary_groups,
    resolve_exercise,
    to_exercise_ref,
)
from .models import (
    Exercise,
    MuscleGroup,
    UserProfile,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from .timeutil import (
    is_date_key,
    is_time_key,
    shift_date_key,
    start_of_week_key,
    today_key,
    valid_timezone,
    week_range,
)
from .utils import (
    as_float,
    as_int,
    as_int64,
    as_map,
    as_slice,
    as_str,
    chunked,
    int_or_now,
    now_ms,
    parse_instructions,
    public_uuid,
    round_even_1,
    truthy,
    unique_strings,
    user_id_of,
)


# ---------------------------------------------------------------------------
# Validation


def validate_weight(weight) -> float:
    value, ok = as_float(weight)
    if not ok or value < 0 or value > 500:
        raise ToolError("INVALID_INPUT", "Weight must be a number from 0 to 500 kg.")
    return value


def validate_reps(reps) -> int:
    value, ok = as_float(reps)
    if not ok or not math.isfinite(value) or value != math.trunc(value) or value < 1 or value > 100:
        raise ToolError("INVALID_INPUT", "Reps must be an integer from 1 to 100.")
    return int(value)


def validate_set(value: dict) -> None:
    data = as_map(value)
    validate_weight(data.get("weight"))
    validate_reps(data.get("reps"))


# ---------------------------------------------------------------------------
# Profile


def _focus_list(value) -> list:
    return parse_instructions(value)


def _profile_map(row: UserProfile) -> dict:
    return {
        "userId": row.user_id,
        "timezone": row.timezone,
        "units": row.units,
        "experience": row.experience,
        "mode": row.mode,
        "daysPerWeek": row.days_per_week,
        "focusGroups": _focus_list(row.focus_groups),
        "createdAt": row.created_at,
        "updatedAt": row.updated_at,
    }


def get_or_create_profile(user_id) -> dict:
    uid = user_id_of(user_id)
    now = now_ms()
    row, _ = UserProfile.objects.get_or_create(
        user_id=uid,
        defaults={
            "timezone": "Europe/Moscow",
            "units": "metric",
            "experience": "intermediate",
            "mode": "growth",
            "days_per_week": 4,
            "focus_groups": [],
            "created_at": now,
            "updated_at": now,
        },
    )
    return _profile_map(row)


def update_profile(user_id, patch: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(patch)
    current = get_or_create_profile(uid)

    tz = as_str(data.get("timezone"))
    if tz == "":
        tz = current["timezone"]
    if tz != "" and not valid_timezone(tz):
        raise ToolError("INVALID_INPUT", "Unknown timezone: " + tz)

    experience = as_str(data.get("experience"))
    if experience == "":
        experience = current["experience"]
    if experience not in ("beginner", "intermediate", "advanced"):
        raise ToolError("INVALID_INPUT", "experience: beginner | intermediate | advanced")

    mode = as_str(data.get("mode"))
    if mode == "":
        mode = current["mode"]
    if mode not in ("growth", "maintain"):
        raise ToolError("INVALID_INPUT", "mode: growth | maintain")

    if "days_per_week" in data and data.get("days_per_week") is not None:
        value, ok = as_float(data.get("days_per_week"))
        if not ok or value != math.trunc(value):
            raise ToolError("INVALID_INPUT", "days_per_week: integer from 2 to 6")
        days = int(value)
    else:
        days = int(current["daysPerWeek"])
    if days < 2 or days > 6:
        raise ToolError("INVALID_INPUT", "days_per_week: integer from 2 to 6")

    if "focus_groups" in data and data.get("focus_groups") is not None:
        raw_focus = data.get("focus_groups")
        if not isinstance(raw_focus, list):
            raise ToolError("INVALID_INPUT", "focus_groups: at most 3 groups")
        focus = list(raw_focus)
    else:
        focus = list(current["focusGroups"]) if isinstance(current["focusGroups"], list) else []
    if len(focus) > 3:
        raise ToolError("INVALID_INPUT", "focus_groups: at most 3 groups")
    known_groups = set(MuscleGroup.objects.values_list("id", flat=True))
    for group in focus:
        group_id = as_str(group)
        if group_id not in known_groups:
            raise ToolError("INVALID_INPUT", "Unknown group: " + group_id)

    units = as_str(data.get("units"))
    if units == "":
        units = current["units"]

    now = now_ms()
    UserProfile.objects.filter(user_id=uid).update(
        timezone=tz,
        units=units,
        experience=experience,
        mode=mode,
        days_per_week=days,
        focus_groups=focus,
        updated_at=now,
    )
    return get_or_create_profile(uid)


def profile_snapshot(user_id) -> dict | None:
    uid = user_id_of(user_id)
    row = UserProfile.objects.filter(user_id=uid).first()
    if row is None:
        return None
    return {"kind": "profile", "profile": _profile_map(row)}


def restore_profile_snapshot(user_id, profile: dict) -> None:
    uid = user_id_of(user_id)
    data = as_map(profile)
    if not data:
        return
    if not UserProfile.objects.filter(user_id=uid).exists():
        return
    focus = data.get("focusGroups")
    focus_value = focus if isinstance(focus, list) else []
    created_at, _ = as_int64(data.get("createdAt"))
    updated_at, _ = as_int64(data.get("updatedAt"))
    days, _ = as_int(data.get("daysPerWeek"))
    UserProfile.objects.filter(user_id=uid).update(
        timezone=as_str(data.get("timezone")),
        units=as_str(data.get("units")),
        experience=as_str(data.get("experience")),
        mode=as_str(data.get("mode")),
        days_per_week=days,
        focus_groups=focus_value,
        created_at=created_at,
        updated_at=updated_at,
    )


# ---------------------------------------------------------------------------
# Bundle assembly and workout reads


def assemble_bundles(user_id, workouts: list[Workout], include_deleted: bool = False) -> list[dict]:
    uid = user_id_of(user_id)
    workouts = list(workouts)
    if not workouts:
        return []
    ids = [workout.id for workout in workouts]

    entries = []
    for part in chunked(ids, 200):
        entries.extend(
            WorkoutExercise.objects.filter(workout_id__in=part).order_by("position")
        )
    sets = []
    for part in chunked(ids, 200):
        queryset = WorkoutSet.objects.filter(workout_id__in=part)
        if not include_deleted:
            queryset = queryset.filter(deleted_at__isnull=True)
        sets.extend(queryset.order_by("position"))

    exercise_ids: list[str] = []
    for entry in entries:
        exercise_ids.append(entry.exercise_id)
    for item in sets:
        exercise_ids.append(item.exercise_id)
    exercise_ids = unique_strings(exercise_ids)
    refs = load_exercise_refs(exercise_ids, uid)
    missing_snapshot_ids = [
        entry.exercise_id
        for entry in entries
        if not isinstance(entry.snapshot, Mapping)
    ]
    derived_snapshots = (
        load_exercise_snapshots(missing_snapshot_ids, uid)
        if missing_snapshot_ids
        else {}
    )

    entries_by_workout: dict[str, list[WorkoutExercise]] = {}
    for entry in entries:
        entries_by_workout.setdefault(entry.workout_id, []).append(entry)
    sets_by_workout_exercise: dict[tuple[str, str], list[WorkoutSet]] = {}
    for item in sets:
        sets_by_workout_exercise.setdefault(
            (item.workout_id, item.exercise_id), []
        ).append(item)

    bundles: list[dict] = []
    for workout in workouts:
        bundle_exercises: list[dict] = []
        for entry in entries_by_workout.get(workout.id, []):
            ref = refs.get(entry.exercise_id)
            if ref is None:
                ref = {
                    "id": entry.exercise_id,
                    "name_ru": entry.exercise_id,
                    "name_en": entry.exercise_id,
                    "primary_muscle_group": {"id": "unknown", "label_ru": "Неизвестно"},
                    "secondary_muscle_groups": [],
                    "equipment": {"id": "unknown", "label_ru": "Неизвестно", "kind": "other"},
                    "category": {"id": "unknown", "label_ru": "Неизвестно"},
                    "target": None,
                }
            exercise_sets = sets_by_workout_exercise.get(
                (workout.id, entry.exercise_id), []
            )
            volume = 0.0
            set_items: list[dict] = []
            for item in exercise_sets:
                volume += float(item.weight_kg) * int(item.reps)
                set_items.append(
                    {
                        "id": item.id,
                        "position": item.position,
                        "weight": item.weight_kg,
                        "reps": item.reps,
                        "createdAt": item.created_at,
                        "updatedAt": item.updated_at,
                        "deletedAt": item.deleted_at,
                    }
                )
            snapshot = (
                entry.snapshot
                if isinstance(entry.snapshot, Mapping)
                else derived_snapshots.get(entry.exercise_id)
            )
            if snapshot is None:
                snapshot = {
                    "id": entry.exercise_id,
                    "name": ref.get("name_en") or entry.exercise_id,
                    "nameRu": ref.get("name_ru") or entry.exercise_id,
                    "aliasRu": "",
                    "category": ref["category"]["id"],
                    "equipment": ref["equipment"]["id"],
                    "target": (
                        ref.get("target") or {}
                    ).get("id", "")
                    if isinstance(ref.get("target"), Mapping)
                    else "",
                    "muscleGroup": ref["primary_muscle_group"]["id"],
                    "secondaryMuscles": [
                        group["id"]
                        for group in ref.get("secondary_muscle_groups", [])
                    ],
                    "searchText": "",
                }
            bundle_exercises.append(
                {
                    "id": entry.id,
                    "exerciseId": entry.exercise_id,
                    "position": entry.position,
                    "exercise": ref,
                    "exerciseSnapshot": snapshot,
                    "volume": volume,
                    "sets": set_items,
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


def get_workout(user_id, query: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(query)
    workout_id = as_str(data.get("id"))
    date = as_str(data.get("date"))
    if date != "" and not is_date_key(date):
        raise ToolError("INVALID_INPUT", "date: YYYY-MM-DD")
    queryset = Workout.objects.filter(user_id=uid, deleted_at__isnull=True)
    if workout_id != "":
        queryset = queryset.filter(id=workout_id)
    if date != "":
        queryset = queryset.filter(date=date)
    row = queryset.order_by("-date", "-start_time", "-created_at").first()
    if row is None:
        raise ToolError(
            "WORKOUT_NOT_FOUND",
            "Workout not found",
            hint="Check the date or id; list_workouts has the list.",
        )
    bundles = assemble_bundles(uid, [row], False)
    return bundles[0]


def list_workouts(user_id, input: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    limit = 20
    if "limit" in data and truthy(data.get("limit")):
        value, ok = as_int(data.get("limit"))
        if ok:
            limit = value
    if limit < 1:
        limit = 1
    if limit > 100:
        limit = 100

    from_val = as_str(data.get("from"))
    if from_val == "":
        from_val = as_str(data.get("from_date"))
    if from_val != "" and not is_date_key(from_val):
        raise ToolError("INVALID_INPUT", "from: YYYY-MM-DD")
    to_val = as_str(data.get("to"))
    if to_val == "":
        to_val = as_str(data.get("to_date"))
    if to_val != "" and not is_date_key(to_val):
        raise ToolError("INVALID_INPUT", "to: YYYY-MM-DD")

    queryset = Workout.objects.filter(user_id=uid, deleted_at__isnull=True)
    if from_val != "":
        queryset = queryset.filter(date__gte=from_val)
    if to_val != "":
        queryset = queryset.filter(date__lte=to_val)
    rows = list(
        queryset.order_by("-date", "-start_time", "-created_at")[: limit + 1]
    )
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]
    bundles = assemble_bundles(uid, rows, False)
    items = []
    for bundle in bundles:
        workout = bundle["workout"]
        exercise_items = bundle["exercises"]
        refs = [item["exercise"] for item in exercise_items]
        set_count = 0
        volume = 0.0
        for item in exercise_items:
            sets_list = item["sets"]
            set_count += len(sets_list)
            for set_item in sets_list:
                volume += float(set_item["weight"]) * int(set_item["reps"])
        items.append(
            {
                "id": workout["id"],
                "date": workout["date"],
                "start_time": workout["startTime"],
                "end_time": workout["endTime"],
                "note": workout["note"],
                "exercises": refs,
                "set_count": set_count,
                "volume": volume,
            }
        )
    return {"ok": True, "items": items, "has_more": has_more}


def _history_rows(user_id: str, exercise_id: str) -> list[dict]:
    rows = (
        WorkoutSet.objects.filter(
            workout__user_id=user_id,
            workout__deleted_at__isnull=True,
            exercise_id=exercise_id,
            deleted_at__isnull=True,
        )
        .order_by("-workout__date", "position")
        .values(
            "id",
            "workout_id",
            "workout__date",
            "workout__start_time",
            "weight_kg",
            "reps",
            "position",
        )
    )
    return [
        {
            "id": row["id"],
            "workout_id": row["workout_id"],
            "date": row["workout__date"],
            "start_time": row["workout__start_time"],
            "weight_kg": row["weight_kg"],
            "reps": row["reps"],
            "position": row["position"],
        }
        for row in rows
    ]


def _compute_stats(rows: list[dict]) -> dict:
    pr = 0.0
    max_reps = 0
    e1rm = 0.0
    total_volume = 0.0
    for row in rows:
        weight = float(row["weight_kg"])
        reps = int(row["reps"])
        if weight > pr:
            pr = weight
        if reps > max_reps:
            max_reps = reps
        estimate = weight * (1 + reps / 30)
        if estimate > e1rm:
            e1rm = estimate
        total_volume += weight * reps
    return {
        "pr": pr,
        "pr_reps": max_reps,
        "e1rm": round_even_1(e1rm),
        "total_sets": len(rows),
        "total_volume": total_volume,
    }


def get_exercise_history(user_id, exercise_input, limit: int = 10) -> dict:
    uid = user_id_of(user_id)
    resolved = resolve_exercise(uid, exercise_input)
    exercise_id = resolved.row.id
    rows = _history_rows(uid, exercise_id)

    by_workout: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in rows:
        if row["workout_id"] not in by_workout:
            order.append(row["workout_id"])
        by_workout.setdefault(row["workout_id"], []).append(row)

    sessions = []
    for workout_id in order:
        workout_sets = sorted(
            by_workout[workout_id], key=lambda item: item["position"]
        )
        top = workout_sets[0]
        for item in workout_sets[1:]:
            if item["weight_kg"] > top["weight_kg"] or (
                item["weight_kg"] == top["weight_kg"] and item["reps"] > top["reps"]
            ):
                top = item
        set_items = []
        volume = 0.0
        for item in workout_sets:
            set_items.append(
                {"id": item["id"], "weight": item["weight_kg"], "reps": item["reps"]}
            )
            volume += float(item["weight_kg"]) * int(item["reps"])
        sessions.append(
            {
                "workout_id": workout_id,
                "date": workout_sets[0]["date"],
                "start_time": workout_sets[0]["start_time"],
                "sets": set_items,
                "volume": volume,
                "top_set": {"weight": top["weight_kg"], "reps": top["reps"]},
            }
        )
    sessions.sort(key=lambda item: item["date"], reverse=True)
    if limit < 1:
        limit = 1
    if limit > 50:
        limit = 50
    if len(sessions) > limit:
        sessions = sessions[:limit]

    stats = _compute_stats(rows)
    return {
        "ok": True,
        "exercise": resolved.ref,
        "stats": {
            "pr": stats["pr"],
            "pr_reps": stats["pr_reps"],
            "e1rm": stats["e1rm"],
            "total_workouts": len(by_workout),
            "total_sets": len(rows),
            "total_volume": stats["total_volume"],
        },
        "sessions": sessions,
    }


def get_personal_records(user_id, exercise_input) -> dict:
    """Personal records and aggregate stats for one exercise (all history)."""
    uid = user_id_of(user_id)
    resolved = resolve_exercise(uid, exercise_input)
    rows = _history_rows(uid, resolved.row.id)
    stats = _compute_stats(rows)
    workout_count = len({row["workout_id"] for row in rows})
    last_used = max((row["date"] for row in rows), default=None)
    return {
        "ok": True,
        "exercise": resolved.ref,
        "stats": {
            "pr": stats["pr"],
            "pr_reps": stats["pr_reps"],
            "e1rm": stats["e1rm"],
            "total_workouts": workout_count,
            "total_sets": stats["total_sets"],
            "total_volume": stats["total_volume"],
            "last_used": last_used,
        },
    }


# ---------------------------------------------------------------------------
# Week summary and context


def _week_totals(user_id: str, from_key: str, to_key: str) -> dict:
    sql = """
        SELECT COUNT(DISTINCT w.id) AS workouts,
               COUNT(s.id) AS sets_count,
               COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
        FROM training_workouts w
        LEFT JOIN training_workout_sets s
          ON s.workout_id = w.id AND s.deleted_at IS NULL
        WHERE w.user_id = %s AND w.deleted_at IS NULL
          AND w.date >= %s AND w.date <= %s
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, [user_id, from_key, to_key])
        row = cursor.fetchone()
    return {
        "workouts": int(row[0] or 0),
        "sets": int(row[1] or 0),
        "volume": float(row[2] or 0),
    }


def get_week_summary(user_id, input: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    profile = get_or_create_profile(uid)
    from_val = as_str(data.get("from"))
    if from_val == "":
        from_val = as_str(data.get("from_date"))
    to_val = as_str(data.get("to"))
    if to_val == "":
        to_val = as_str(data.get("to_date"))
    if from_val != "" and not is_date_key(from_val):
        raise ToolError("INVALID_INPUT", "from: YYYY-MM-DD")
    if to_val != "" and not is_date_key(to_val):
        raise ToolError("INVALID_INPUT", "to: YYYY-MM-DD")
    dates = week_range(profile["timezone"], from_val, to_val)

    totals = _week_totals(uid, dates["from"], dates["to"])

    group_sql = """
        SELECT mg.id, mg.label_ru, COUNT(s.id) AS sets_count,
               COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
        FROM training_workout_sets s
        JOIN training_workouts w ON w.id = s.workout_id
        JOIN training_exercises e ON e.id = s.exercise_id
        JOIN training_muscle_groups mg ON mg.id = e.primary_muscle_group_id
        WHERE w.user_id = %s AND w.deleted_at IS NULL AND s.deleted_at IS NULL
          AND w.date >= %s AND w.date <= %s
        GROUP BY mg.id, mg.label_ru, mg.sort_order
        ORDER BY mg.sort_order
    """
    equip_sql = """
        SELECT eq.id, eq.label_ru, COUNT(s.id) AS sets_count,
               COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
        FROM training_workout_sets s
        JOIN training_workouts w ON w.id = s.workout_id
        JOIN training_exercises e ON e.id = s.exercise_id
        JOIN training_equipment eq ON eq.id = e.equipment_id
        WHERE w.user_id = %s AND w.deleted_at IS NULL AND s.deleted_at IS NULL
          AND w.date >= %s AND w.date <= %s
        GROUP BY eq.id, eq.label_ru, eq.sort_order
        ORDER BY eq.sort_order
    """
    by_muscle_group = []
    by_equipment = []
    with connection.cursor() as cursor:
        cursor.execute(group_sql, [uid, dates["from"], dates["to"]])
        for row in cursor.fetchall():
            by_muscle_group.append(
                {
                    "id": row[0],
                    "label_ru": row[1],
                    "sets": int(row[2] or 0),
                    "volume": float(row[3] or 0),
                }
            )
        cursor.execute(equip_sql, [uid, dates["from"], dates["to"]])
        for row in cursor.fetchall():
            by_equipment.append(
                {
                    "id": row[0],
                    "label_ru": row[1],
                    "sets": int(row[2] or 0),
                    "volume": float(row[3] or 0),
                }
            )

    return {
        "ok": True,
        "from": dates["from"],
        "to": dates["to"],
        "timezone": profile["timezone"],
        "workouts": totals["workouts"],
        "sets": totals["sets"],
        "volume": totals["volume"],
        "by_muscle_group": by_muscle_group,
        "by_equipment": by_equipment,
    }


def get_context(user_id) -> dict:
    uid = user_id_of(user_id)
    profile = get_or_create_profile(uid)
    tz = profile["timezone"]
    today = today_key(tz)
    week_start = start_of_week_key(today)
    previous_start = shift_date_key(week_start, -7)
    previous_end = shift_date_key(week_start, -1)
    current = _week_totals(uid, week_start, today)
    previous = _week_totals(uid, previous_start, previous_end)

    latest = None
    latest_row = (
        Workout.objects.filter(user_id=uid, deleted_at__isnull=True)
        .order_by("-date", "-start_time", "-created_at")
        .first()
    )
    if latest_row is not None:
        bundles = assemble_bundles(uid, [latest_row], False)
        if bundles:
            latest = bundles[0]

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
            "workouts": current["workouts"],
            "sets": current["sets"],
            "volume": current["volume"],
            "delta_volume": current["volume"] - previous["volume"],
            "delta_sets": current["sets"] - previous["sets"],
            "delta_workouts": current["workouts"] - previous["workouts"],
        },
        "last_workout": latest,
        "usage_hint": "To search exercises, call get_exercise_facets first; the date is already in the user's timezone.",
    }


# ---------------------------------------------------------------------------
# Writes (MCP/service paths)


def log_workout(user_id, input: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    with transaction.atomic():
        profile = get_or_create_profile(uid)
        date = as_str(data.get("date"))
        if date == "":
            date = today_key(profile["timezone"])
        if not is_date_key(date):
            raise ToolError("INVALID_INPUT", "date: YYYY-MM-DD")
        exercises_raw = as_slice(data.get("exercises"))
        if len(exercises_raw) == 0:
            raise ToolError("INVALID_INPUT", "Add at least one exercise.")

        merged_order: list[str] = []
        merged: dict[str, dict] = {}
        for raw in exercises_raw:
            item = as_map(raw)
            resolved = resolve_exercise(uid, as_str(item.get("exercise")))
            raw_sets = as_slice(item.get("sets"))
            set_items = []
            for set_raw in raw_sets:
                set_map = as_map(set_raw)
                validate_set(set_map)
                set_items.append(set_map)
            exercise_id = resolved.row.id
            entry = merged.get(exercise_id)
            if entry is not None:
                entry["sets"].extend(set_items)
            else:
                merged[exercise_id] = {
                    "exercise_id": exercise_id,
                    "ref": resolved.ref,
                    "resolved": resolved,
                    "sets": set_items,
                }
                merged_order.append(exercise_id)

        now = now_ms()
        workout_id = public_uuid()
        note = None
        note_value = as_str(data.get("note"))
        if note_value != "":
            note = note_value
        elif "note" in data and data.get("note") is not None:
            raw_note = data.get("note")
            if isinstance(raw_note, str) and raw_note == "":
                note = ""
        workout = Workout.objects.create(
            id=workout_id,
            user_id=uid,
            date=date,
            start_time=None,
            end_time=None,
            note=note,
            created_at=now,
            updated_at=now,
            deleted_at=None,
            source="mcp",
        )
        for index, exercise_id in enumerate(merged_order, start=1):
            item = merged[exercise_id]
            resolved_item = item.get("resolved")
            snapshot = (
                exercise_snapshot_from_row(
                    resolved_item.row,
                    [
                        group["id"]
                        for group in resolved_item.ref.get(
                            "secondary_muscle_groups", []
                        )
                    ],
                )
                if resolved_item is not None
                else None
            )
            WorkoutExercise.objects.create(
                id=public_uuid(),
                workout_id=workout_id,
                exercise_id=exercise_id,
                position=index,
                snapshot=snapshot,
                created_at=now,
                updated_at=now,
            )
            for set_index, set_value in enumerate(item["sets"], start=1):
                weight, _ = as_float(set_value.get("weight"))
                reps, _ = as_int(set_value.get("reps"))
                WorkoutSet.objects.create(
                    id=public_uuid(),
                    workout_id=workout_id,
                    exercise_id=exercise_id,
                    position=set_index,
                    weight_kg=weight,
                    reps=reps,
                    created_at=now,
                    updated_at=now,
                )

        bundles = assemble_bundles(uid, [workout], False)
        refs = [merged[exercise_id]["ref"] for exercise_id in merged_order]
        return {
            "ok": True,
            "duplicate": False,
            "workout": bundles[0],
            "resolved_date": date,
            "exercises": refs,
        }


def append_sets(user_id, input: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    workout_id = as_str(data.get("workout_id"))
    with transaction.atomic():
        workout = Workout.objects.filter(
            id=workout_id, user_id=uid, deleted_at__isnull=True
        ).first()
        if workout is None:
            raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
        resolved = resolve_exercise(uid, as_str(data.get("exercise")))
        sets_raw = as_slice(data.get("sets"))
        if len(sets_raw) == 0:
            raise ToolError("INVALID_INPUT", "At least one set is required.")
        sets_to_add = []
        for set_raw in sets_raw:
            set_map = as_map(set_raw)
            validate_set(set_map)
            sets_to_add.append(set_map)

        existing_entries = list(
            WorkoutExercise.objects.filter(workout_id=workout.id).order_by("position")
        )
        found_entry = any(
            entry.exercise_id == resolved.row.id for entry in existing_entries
        )
        now = now_ms()
        if not found_entry:
            WorkoutExercise.objects.create(
                id=public_uuid(),
                workout_id=workout.id,
                exercise_id=resolved.row.id,
                position=len(existing_entries) + 1,
                snapshot=exercise_snapshot_from_row(
                    resolved.row,
                    [
                        group["id"]
                        for group in resolved.ref.get(
                            "secondary_muscle_groups", []
                        )
                    ],
                ),
                created_at=now,
                updated_at=now,
            )
        existing_sets = list(
            WorkoutSet.objects.filter(
                workout_id=workout.id,
                exercise_id=resolved.row.id,
                deleted_at__isnull=True,
            ).order_by("position")
        )
        start = max((item.position for item in existing_sets), default=0)
        for index, set_value in enumerate(sets_to_add, start=1):
            weight, _ = as_float(set_value.get("weight"))
            reps, _ = as_int(set_value.get("reps"))
            WorkoutSet.objects.create(
                id=public_uuid(),
                workout_id=workout.id,
                exercise_id=resolved.row.id,
                position=start + index,
                weight_kg=weight,
                reps=reps,
                created_at=now,
                updated_at=now,
            )
        Workout.objects.filter(id=workout.id).update(updated_at=now)
        workout.updated_at = now
        bundles = assemble_bundles(uid, [workout], False)
        return {
            "ok": True,
            "duplicate": False,
            "workout": bundles[0],
            "exercise": resolved.ref,
        }


def _find_active_set_for_user(user_id: str, set_id: str) -> WorkoutSet | None:
    return (
        WorkoutSet.objects.select_related("workout")
        .filter(
            id=set_id,
            workout__user_id=user_id,
            workout__deleted_at__isnull=True,
            deleted_at__isnull=True,
        )
        .first()
    )


def update_set(user_id, input: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    set_id = as_str(data.get("set_id"))
    with transaction.atomic():
        entry = _find_active_set_for_user(uid, set_id)
        if entry is None:
            raise ToolError("SET_NOT_FOUND", "Set not found.")
        has_weight = "weight" in data
        weight_raw = data.get("weight")
        has_reps = "reps" in data
        reps_raw = data.get("reps")
        if (not has_weight or weight_raw is None) and (not has_reps or reps_raw is None):
            raise ToolError("INVALID_INPUT", "Provide weight and/or reps.")
        if has_weight and weight_raw is not None:
            validate_weight(weight_raw)
        if has_reps and reps_raw is not None:
            validate_reps(reps_raw)

        before = {"weight": entry.weight_kg, "reps": entry.reps}
        now = now_ms()
        new_weight = entry.weight_kg
        if has_weight and weight_raw is not None:
            new_weight, _ = as_float(weight_raw)
        new_reps = entry.reps
        if has_reps and reps_raw is not None:
            new_reps, _ = as_int(reps_raw)
        WorkoutSet.objects.filter(id=entry.id).update(
            weight_kg=new_weight, reps=new_reps, updated_at=now
        )
        Workout.objects.filter(id=entry.workout_id).update(updated_at=now)
        refs = load_exercise_refs([entry.exercise_id], uid)
        return {
            "ok": True,
            "set": {
                "id": entry.id,
                "workout_id": entry.workout_id,
                "weight": new_weight,
                "reps": new_reps,
                "position": entry.position,
            },
            "exercise": refs.get(entry.exercise_id),
            "before": before,
        }


def delete_set(user_id, set_id: str) -> dict:
    uid = user_id_of(user_id)
    with transaction.atomic():
        entry = _find_active_set_for_user(uid, set_id)
        if entry is None:
            raise ToolError("SET_NOT_FOUND", "Set not found.")
        now = now_ms()
        WorkoutSet.objects.filter(id=entry.id).update(
            deleted_at=now, updated_at=now
        )
        Workout.objects.filter(id=entry.workout_id).update(updated_at=now)
        refs = load_exercise_refs([entry.exercise_id], uid)
        return {
            "ok": True,
            "deleted_set_id": set_id,
            "workout_id": entry.workout_id,
            "exercise": refs.get(entry.exercise_id),
            "deleted_at": now,
        }


def update_workout(user_id, workout_id: str, patch: dict) -> dict:
    """Update date/start_time/end_time/note of an owned active workout."""
    uid = user_id_of(user_id)
    data = as_map(patch)
    with transaction.atomic():
        workout = Workout.objects.filter(
            id=workout_id, user_id=uid, deleted_at__isnull=True
        ).first()
        if workout is None:
            raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
        date = workout.date
        if "date" in data:
            date = as_str(data.get("date"))
            if not is_date_key(date):
                raise ToolError("INVALID_INPUT", "date: YYYY-MM-DD")
        start_time = workout.start_time
        if "start_time" in data or "startTime" in data:
            raw = data.get("startTime") if "startTime" in data else data.get("start_time")
            start_time = raw if isinstance(raw, str) else None
            if start_time not in (None, "") and not is_time_key(start_time):
                raise ToolError("INVALID_INPUT", "start_time: HH:mm")
        end_time = workout.end_time
        if "end_time" in data or "endTime" in data:
            raw = data.get("endTime") if "endTime" in data else data.get("end_time")
            end_time = raw if isinstance(raw, str) else None
            if end_time not in (None, "") and not is_time_key(end_time):
                raise ToolError("INVALID_INPUT", "end_time: HH:mm")
        note = workout.note
        if "note" in data:
            raw = data.get("note")
            note = raw if isinstance(raw, str) else None
        now = now_ms()
        Workout.objects.filter(id=workout.id).update(
            date=date,
            start_time=start_time,
            end_time=end_time,
            note=note,
            updated_at=now,
        )
        workout.date = date
        workout.start_time = start_time
        workout.end_time = end_time
        workout.note = note
        workout.updated_at = now
        return assemble_bundles(uid, [workout], False)[0]


def soft_delete_workout(user_id, workout_id: str) -> dict:
    uid = user_id_of(user_id)
    with transaction.atomic():
        workout = Workout.objects.filter(
            id=workout_id, user_id=uid, deleted_at__isnull=True
        ).first()
        if workout is None:
            raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
        now = now_ms()
        Workout.objects.filter(id=workout.id).update(
            deleted_at=now, updated_at=now
        )
        workout.deleted_at = now
        workout.updated_at = now
        bundles = assemble_bundles(uid, [workout], False)
        return {"workout": bundles[0], "deleted_at": now}


# ---------------------------------------------------------------------------
# Snapshots and undo/audit restore


def workout_snapshot(user_id, workout_id: str) -> dict | None:
    uid = user_id_of(user_id)
    workout = Workout.objects.filter(id=workout_id, user_id=uid).first()
    if workout is None:
        return None
    bundles = assemble_bundles(uid, [workout], True)
    if not bundles:
        return None
    return bundles[0]


def set_snapshot(user_id, set_id: str) -> dict | None:
    uid = user_id_of(user_id)
    row = (
        WorkoutSet.objects.select_related("workout")
        .filter(id=set_id, workout__user_id=uid)
        .first()
    )
    if row is None:
        return None
    return {
        "kind": "set",
        "set": {
            "id": row.id,
            "workoutId": row.workout_id,
            "exerciseId": row.exercise_id,
            "position": row.position,
            "weight": row.weight_kg,
            "reps": row.reps,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
            "deletedAt": row.deleted_at,
        },
    }


def _snapshot_int64(data: dict, key: str):
    if key in data and data.get(key) is not None:
        value, ok = as_int64(data.get(key))
        if ok:
            return value
    return None


def _snapshot_string(data: dict, key: str):
    if key in data and data.get(key) is not None:
        value = data.get(key)
        if isinstance(value, str):
            return value
    return None


def _int_of(value) -> int:
    parsed, _ = as_int(value)
    return parsed


def restore_workout(user_id, snapshot: dict) -> None:
    uid = user_id_of(user_id)
    data = as_map(snapshot)
    workout_map = as_map(data.get("workout"))
    workout_id = as_str(workout_map.get("id"))
    with transaction.atomic():
        if not Workout.objects.filter(id=workout_id, user_id=uid).exists():
            raise ToolError("WORKOUT_NOT_FOUND", "Cannot undo: workout not found.")
        WorkoutSet.objects.filter(workout_id=workout_id).delete()
        WorkoutExercise.objects.filter(workout_id=workout_id).delete()
        created_at, _ = as_int64(workout_map.get("createdAt"))
        updated_at, _ = as_int64(workout_map.get("updatedAt"))
        Workout.objects.filter(id=workout_id, user_id=uid).update(
            date=as_str(workout_map.get("date")),
            start_time=_snapshot_string(workout_map, "startTime"),
            end_time=_snapshot_string(workout_map, "endTime"),
            note=_snapshot_string(workout_map, "note"),
            created_at=created_at,
            updated_at=updated_at,
            deleted_at=_snapshot_int64(workout_map, "deletedAt"),
            source=as_str(workout_map.get("source")),
        )
        exercises_raw = data.get("exercises")
        if not isinstance(exercises_raw, list):
            exercises_raw = []
        for ex_raw in exercises_raw:
            ex = as_map(ex_raw)
            exercise_id = as_str(ex.get("exerciseId"))
            entry_id = as_str(ex.get("id")) or public_uuid()
            raw_snapshot = ex.get("exerciseSnapshot")
            snapshot = dict(raw_snapshot) if isinstance(raw_snapshot, Mapping) else None
            WorkoutExercise.objects.create(
                id=entry_id,
                workout_id=workout_id,
                exercise_id=exercise_id,
                position=_int_of(ex.get("position")),
                snapshot=snapshot,
                created_at=created_at,
                updated_at=updated_at,
            )
            sets = ex.get("sets")
            if not isinstance(sets, list):
                sets = []
            for set_raw in sets:
                set_map = as_map(set_raw)
                weight, _ = as_float(set_map.get("weight"))
                set_created, _ = as_int64(set_map.get("createdAt"))
                set_updated, _ = as_int64(set_map.get("updatedAt"))
                WorkoutSet.objects.create(
                    id=as_str(set_map.get("id")),
                    workout_id=workout_id,
                    exercise_id=exercise_id,
                    position=_int_of(set_map.get("position")),
                    weight_kg=weight,
                    reps=_int_of(set_map.get("reps")),
                    created_at=set_created,
                    updated_at=set_updated,
                    deleted_at=_snapshot_int64(set_map, "deletedAt"),
                )


def hard_delete_workout(user_id, workout_id: str) -> None:
    uid = user_id_of(user_id)
    with transaction.atomic():
        if not Workout.objects.filter(id=workout_id, user_id=uid).exists():
            return
        WorkoutSet.objects.filter(workout_id=workout_id).delete()
        WorkoutExercise.objects.filter(workout_id=workout_id).delete()
        Workout.objects.filter(id=workout_id, user_id=uid).delete()


def restore_set(snapshot: dict, user_id=None) -> None:
    data = as_map(snapshot)
    set_map = as_map(data.get("set"))
    set_id = as_str(set_map.get("id"))
    workout_id = as_str(set_map.get("workoutId"))
    if user_id is not None:
        uid = user_id_of(user_id)
        if not Workout.objects.filter(id=workout_id, user_id=uid).exists():
            raise ToolError("SET_NOT_FOUND", "Set not found.")
        existing_owner = (
            WorkoutSet.objects.filter(id=set_id)
            .values_list("workout__user_id", flat=True)
            .first()
        )
        if existing_owner is not None and existing_owner != uid:
            raise ToolError("SET_NOT_FOUND", "Set not found.")
    weight, _ = as_float(set_map.get("weight"))
    created_at, _ = as_int64(set_map.get("createdAt"))
    updated_at, _ = as_int64(set_map.get("updatedAt"))
    values = {
        "workout_id": workout_id,
        "exercise_id": as_str(set_map.get("exerciseId")),
        "position": _int_of(set_map.get("position")),
        "weight_kg": weight,
        "reps": _int_of(set_map.get("reps")),
        "created_at": created_at,
        "updated_at": updated_at,
        "deleted_at": _snapshot_int64(set_map, "deletedAt"),
    }
    if WorkoutSet.objects.filter(id=set_id).exists():
        WorkoutSet.objects.filter(id=set_id).update(**values)
    else:
        WorkoutSet.objects.create(id=set_id, **values)


def hard_delete_set(set_id: str, user_id=None) -> None:
    queryset = WorkoutSet.objects.filter(id=set_id)
    if user_id is not None:
        queryset = queryset.filter(workout__user_id=user_id_of(user_id))
    queryset.delete()
