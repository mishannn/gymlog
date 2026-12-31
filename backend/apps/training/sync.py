"""Training sync: bundle application with LWW/tombstones and full state.

Ported from internal/syncsvc/service.go for workouts, sets and custom exercises.
Nutrition keys are intentionally handled by the nutrition app; HTTP/MCP
adapters combine ``get_sync_state`` here with the nutrition state.
"""

from __future__ import annotations

from collections.abc import Mapping

from django.db import transaction
from django.db.models import Q

from apps.common.errors import ToolError

from .exercises import (
    list_custom_exercises,
    load_exercise_rows,
    load_exercise_snapshots,
    load_secondary_groups,
    merge_custom_from_sync,
    to_exercise_ref,
)
from .models import (
    Exercise,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from .timeutil import is_date_key, is_time_key
from .utils import (
    as_float,
    as_int,
    as_map,
    as_slice,
    as_str,
    chunked,
    deterministic_id,
    int_or_now,
    js_number_string,
    now_ms,
    number_value,
    parse_instructions,
    ptr_equal,
    public_uuid,
    string_ptr_if,
    unique_strings,
    user_id_of,
)
from .workouts import (
    assemble_bundles,
    get_or_create_profile,
    validate_set,
)


def validate_sync_shape(payload: Mapping) -> None:
    data = as_map(payload)
    workouts_list = data.get("workouts")
    if not isinstance(workouts_list, (list, tuple)) or len(workouts_list) > 5000:
        raise ToolError("INVALID_INPUT", "workouts must be an array of at most 5000 items.")
    for bundle_raw in workouts_list:
        if not isinstance(bundle_raw, Mapping):
            raise ToolError("INVALID_INPUT", "Invalid workout bundle.")
        exercises_list = bundle_raw.get("exercises")
        if not isinstance(exercises_list, (list, tuple)) or len(exercises_list) > 200:
            raise ToolError("INVALID_INPUT", "exercises must be an array of at most 200 items.")
        for item_raw in exercises_list:
            if not isinstance(item_raw, Mapping):
                raise ToolError("INVALID_INPUT", "sets must be an array of at most 500 items.")
            if "exerciseSnapshot" in item_raw:
                snapshot_value = item_raw.get("exerciseSnapshot")
                if snapshot_value is not None and not isinstance(snapshot_value, Mapping):
                    raise ToolError(
                        "INVALID_INPUT",
                        "exerciseSnapshot must be an object or null.",
                    )
            sets = item_raw.get("sets")
            if not isinstance(sets, (list, tuple)) or len(sets) > 500:
                raise ToolError("INVALID_INPUT", "sets must be an array of at most 500 items.")

    for key in (
        "deletedWorkoutIds",
        "deletedSetIds",
        "deletedExerciseIds",
        "deletedMealIds",
        "deletedMealItemIds",
    ):
        if key not in data or data.get(key) is None:
            continue
        value = data.get(key)
        if not isinstance(value, (list, tuple)) or len(value) > 5000:
            raise ToolError("INVALID_INPUT", key + " must be an array of ids.")
        for item in value:
            if not isinstance(item, str) or len(item) < 1 or len(item) > 200:
                raise ToolError("INVALID_INPUT", key + " must be an array of ids.")

    if "customExercises" in data and data.get("customExercises") is not None:
        value = data.get("customExercises")
        if not isinstance(value, (list, tuple)) or len(value) > 5000:
            raise ToolError(
                "INVALID_INPUT",
                "customExercises must be an array of at most 5000 items.",
            )

    if "foodItems" in data and data.get("foodItems") is not None:
        value = data.get("foodItems")
        if not isinstance(value, (list, tuple)) or len(value) > 5000:
            raise ToolError("INVALID_INPUT", "foodItems must be an array of at most 5000 items.")

    if "meals" in data and data.get("meals") is not None:
        value = data.get("meals")
        if not isinstance(value, (list, tuple)) or len(value) > 5000:
            raise ToolError("INVALID_INPUT", "meals must be an array of at most 5000 items.")
        for raw in value:
            if not isinstance(raw, Mapping):
                raise ToolError("INVALID_INPUT", "Invalid meal bundle.")
            items = raw.get("items")
            if not isinstance(items, (list, tuple)) or len(items) > 100:
                raise ToolError(
                    "INVALID_INPUT", "meal items must be an array of at most 100 items."
                )
            for item_raw in items:
                if not isinstance(item_raw, Mapping):
                    continue
                if "foodSnapshot" in item_raw:
                    snapshot_value = item_raw.get("foodSnapshot")
                    if snapshot_value is not None and not isinstance(
                        snapshot_value, Mapping
                    ):
                        raise ToolError(
                            "INVALID_INPUT",
                            "foodSnapshot must be an object or null.",
                        )


def merge_notes(server: str | None, client: str | None) -> str | None:
    left = (server or "").strip()
    right = (client or "").strip()
    if not left:
        if not right:
            return None
        return right
    if not right:
        return left
    if left == right:
        return left
    if right in left:
        return left
    if left in right:
        return right
    return left + "\n\n---\n\n" + right


def _string_list(value) -> list[str]:
    out: list[str] = []
    for item in as_slice(value):
        if isinstance(item, str):
            out.append(item)
        elif item is not None:
            out.append(as_str(item))
    return out


def _normalize_incoming_workout(input_data: Mapping) -> dict:
    workout = as_map(input_data.get("workout"))
    workout_id = workout.get("id")
    if not isinstance(workout_id, str) or workout_id == "":
        raise ToolError("INVALID_INPUT", "The workout has no id.")
    if not is_date_key(workout.get("date")):
        raise ToolError(
            "INVALID_INPUT", f"Invalid workout date {workout_id}: YYYY-MM-DD"
        )
    for key in ("startTime", "endTime"):
        value = workout.get(key)
        if isinstance(value, str) and value != "" and not is_time_key(value):
            raise ToolError(
                "INVALID_INPUT", f"Invalid workout time {workout_id}: {key} must be HH:mm"
            )
    seen_exercises: set[str] = set()
    exercises_out: list[dict] = []
    raw_exercises = as_slice(input_data.get("exercises"))
    for ex_raw in raw_exercises:
        item = as_map(ex_raw)
        exercise_id = item.get("exerciseId")
        if not isinstance(exercise_id, str) or exercise_id == "":
            raise ToolError("INVALID_INPUT", "The exercise has no exerciseId.")
        if exercise_id in seen_exercises:
            raise ToolError(
                "INVALID_INPUT",
                f"Exercise {exercise_id} appears twice in the workout; merge the sets.",
            )
        seen_exercises.add(exercise_id)
        seen_sets: set[str] = set()
        sets_out: list[dict] = []
        for set_raw in as_slice(item.get("sets")):
            set_value = as_map(set_raw)
            set_id = set_value.get("id")
            if not isinstance(set_id, str) or set_id == "":
                raise ToolError("INVALID_INPUT", "The set has no id.")
            if set_id in seen_sets:
                raise ToolError("INVALID_INPUT", f"Set {set_id} appears twice.")
            seen_sets.add(set_id)
            weight, ok_w = number_value(set_value.get("weight"))
            reps, ok_r = number_value(set_value.get("reps"))
            if not ok_w or not ok_r:
                raise ToolError("INVALID_INPUT", "Set weight and reps are required.")
            validate_set({"weight": weight, "reps": reps})
            sets_out.append(set_value)
        exercises_out.append({"id": item.get("id"), "sets": sets_out, "raw": item})
    return {"workout": workout, "exercises": exercises_out}


def _workouts_by_ids(ids: list[str]) -> list[Workout]:
    result: list[Workout] = []
    for part in chunked(ids, 200):
        result.extend(Workout.objects.filter(id__in=part))
    return result


def _sets_with_owners_by_ids(ids: list[str]) -> list[WorkoutSet]:
    result: list[WorkoutSet] = []
    for part in chunked(ids, 200):
        result.extend(
            WorkoutSet.objects.select_related("workout").filter(id__in=part)
        )
    return result


def _exercises_by_ids(ids: list[str], user_id: str) -> list[Exercise]:
    result: list[Exercise] = []
    for part in chunked(ids, 200):
        result.extend(
            Exercise.objects.filter(id__in=part).filter(
                Q(owner_id__isnull=True) | Q(owner_id=user_id)
            )
        )
    return result


def apply_sync_training(user_id, payload: Mapping) -> None:
    """Apply the training part of a sync payload atomically.

    Ownership conflicts raise WORKOUT_ID_CONFLICT / SET_ID_CONFLICT. The
    function is safe to call inside a larger transaction together with the
    nutrition sync service.
    """
    uid = user_id_of(user_id)
    data = as_map(payload)
    validate_sync_shape(data)

    with transaction.atomic():
        get_or_create_profile(uid)
        raw_workouts = as_slice(data.get("workouts"))
        incoming_workouts = [
            _normalize_incoming_workout(as_map(raw)) for raw in raw_workouts
        ]

        seen_workout_ids: set[str] = set()
        seen_payload_set_ids: set[str] = set()
        for bundle in incoming_workouts:
            wid = as_str(bundle["workout"].get("id"))
            if wid in seen_workout_ids:
                raise ToolError(
                    "INVALID_INPUT",
                    f"Workout {wid} appears twice in the request; send it as a single bundle.",
                )
            seen_workout_ids.add(wid)
            for item in bundle["exercises"]:
                for set_value in item["sets"]:
                    set_id = as_str(set_value.get("id"))
                    if set_id in seen_payload_set_ids:
                        raise ToolError(
                            "INVALID_INPUT", f"Set {set_id} appears twice."
                        )
                    seen_payload_set_ids.add(set_id)

        workout_ids = [
            as_str(bundle["workout"].get("id")) for bundle in incoming_workouts
        ]
        existing_rows = _workouts_by_ids(unique_strings(workout_ids))
        for row in existing_rows:
            if row.user_id != uid:
                raise ToolError(
                    "WORKOUT_ID_CONFLICT",
                    f"Workout {row.id} already belongs to another user.",
                    hint="Importing another user's workout is not allowed. Change the id or clear local data.",
                )

        deleted_workout_ids = unique_strings(_string_list(data.get("deletedWorkoutIds")))
        deletion_rows = _workouts_by_ids(deleted_workout_ids)
        for row in deletion_rows:
            if row.user_id != uid:
                raise ToolError(
                    "WORKOUT_ID_CONFLICT",
                    f"Workout {row.id} already belongs to another user.",
                    hint="Deleting another user's workouts is not allowed.",
                )

        deleted_set_ids = unique_strings(_string_list(data.get("deletedSetIds")))
        set_deletion_rows = _sets_with_owners_by_ids(deleted_set_ids)
        for row in set_deletion_rows:
            if row.workout.user_id != uid:
                raise ToolError(
                    "SET_ID_CONFLICT",
                    f"Set {row.id} belongs to another user's workout.",
                    hint="Deleting another user's sets is not allowed.",
                )

        if deleted_workout_ids:
            deleted_at = now_ms()
            for part in chunked(deleted_workout_ids, 200):
                Workout.objects.filter(
                    user_id=uid, deleted_at__isnull=True, id__in=part
                ).update(deleted_at=deleted_at, updated_at=deleted_at)
        if deleted_set_ids:
            deleted_at = now_ms()
            for part in chunked(deleted_set_ids, 200):
                WorkoutSet.objects.filter(
                    workout__user_id=uid,
                    deleted_at__isnull=True,
                    id__in=part,
                ).update(deleted_at=deleted_at, updated_at=deleted_at)

        deleted_set_id_set = set(deleted_set_ids)
        deleted_workout_id_set = set(deleted_workout_ids)
        already_deleted = {
            row.id for row in existing_rows if row.deleted_at is not None
        }
        active_incoming = [
            bundle
            for bundle in incoming_workouts
            if as_str(bundle["workout"].get("id")) not in deleted_workout_id_set
            and as_str(bundle["workout"].get("id")) not in already_deleted
        ]

        remap = merge_custom_from_sync(uid, as_slice(data.get("customExercises")))

        existing_by_id = {row.id: row for row in existing_rows}

        all_exercise_ids_order: list[str] = []
        all_exercise_ids: set[str] = set()
        for bundle in active_incoming:
            for item in bundle["exercises"]:
                original = as_str(item["raw"].get("exerciseId"))
                exercise_id = remap.get(original, original)
                if exercise_id not in all_exercise_ids:
                    all_exercise_ids.add(exercise_id)
                    all_exercise_ids_order.append(exercise_id)
        known_ids_slice = [
            row.id for row in _exercises_by_ids(all_exercise_ids_order, uid)
        ]
        known_ids = set(known_ids_slice)
        missing = [
            exercise_id
            for exercise_id in all_exercise_ids_order
            if exercise_id not in known_ids
        ]
        if missing:
            shown = missing[:10]
            raise ToolError(
                "INVALID_INPUT",
                "Unknown exercises: "
                + ", ".join(shown)
                + ". Pass them in customExercises.",
            )
        derived_snapshots = load_exercise_snapshots(all_exercise_ids_order, uid)

        incoming_set_ids: list[str] = []
        seen_set_ids: set[str] = set()
        for bundle in active_incoming:
            for item in bundle["exercises"]:
                for set_value in item["sets"]:
                    set_id = as_str(set_value.get("id"))
                    if set_id not in seen_set_ids:
                        seen_set_ids.add(set_id)
                        incoming_set_ids.append(set_id)
        existing_set_by_id: dict[str, WorkoutSet] = {}
        set_owner_by_id: dict[str, str] = {}
        for row in _sets_with_owners_by_ids(incoming_set_ids):
            existing_set_by_id[row.id] = row
            set_owner_by_id[row.id] = row.workout.user_id

        incoming_entry_ids: list[str] = []
        seen_entry_ids: set[str] = set()
        for bundle in active_incoming:
            for item in bundle["exercises"]:
                candidate = item.get("id")
                if (
                    isinstance(candidate, str)
                    and candidate != ""
                    and candidate not in seen_entry_ids
                ):
                    seen_entry_ids.add(candidate)
                    incoming_entry_ids.append(candidate)
        known_entry_ids: set[str] = set()
        for part in chunked(incoming_entry_ids, 200):
            known_entry_ids.update(
                WorkoutExercise.objects.filter(id__in=part).values_list(
                    "id", flat=True
                )
            )

        now = now_ms()
        for bundle in active_incoming:
            incoming = bundle["workout"]
            workout_id = as_str(incoming.get("id"))
            existing = existing_by_id.get(workout_id)
            if existing is None:
                note_ptr = None
                if "note" in incoming:
                    raw_note = incoming.get("note")
                    if isinstance(raw_note, str) and raw_note != "":
                        note_ptr = raw_note
                merged_note = merge_notes(None, note_ptr)
                workout_row = Workout(
                    id=workout_id,
                    user_id=uid,
                    date=as_str(incoming.get("date")),
                    start_time=string_ptr_if(incoming.get("startTime")),
                    end_time=string_ptr_if(incoming.get("endTime")),
                    note=merged_note,
                    created_at=int_or_now(incoming.get("createdAt"), now),
                    updated_at=int_or_now(incoming.get("updatedAt"), now),
                    deleted_at=None,
                    source="web",
                )
                if not Workout.objects.filter(id=workout_id).exists():
                    Workout.objects.create(
                        id=workout_row.id,
                        user_id=workout_row.user_id,
                        date=workout_row.date,
                        start_time=workout_row.start_time,
                        end_time=workout_row.end_time,
                        note=workout_row.note,
                        created_at=workout_row.created_at,
                        updated_at=workout_row.updated_at,
                        deleted_at=None,
                        source=workout_row.source,
                    )
                existing = workout_row
                existing_by_id[workout_id] = existing
            else:
                has_updated = "updatedAt" in incoming
                incoming_updated_raw = incoming.get("updatedAt")
                incoming_is_newer = (not has_updated) or incoming_updated_raw is None
                if not incoming_is_newer:
                    value, ok = as_float(incoming_updated_raw)
                    if ok:
                        incoming_is_newer = value > float(existing.updated_at)
                date = existing.date
                if incoming_is_newer:
                    date = as_str(incoming.get("date"))
                start_time = existing.start_time
                if incoming_is_newer:
                    start_time = string_ptr_if(incoming.get("startTime"))
                end_time = existing.end_time
                if incoming_is_newer:
                    end_time = string_ptr_if(incoming.get("endTime"))
                incoming_note = string_ptr_if(incoming.get("note"))
                note = merge_notes(existing.note, incoming_note)
                changed = (
                    not ptr_equal(note, existing.note)
                    or date != existing.date
                    or not ptr_equal(start_time, existing.start_time)
                    or not ptr_equal(end_time, existing.end_time)
                )
                if changed:
                    Workout.objects.filter(id=existing.id).update(
                        date=date,
                        start_time=start_time,
                        end_time=end_time,
                        note=note,
                        updated_at=now,
                    )
                    existing.date = date
                    existing.start_time = start_time
                    existing.end_time = end_time
                    existing.note = note
                    existing.updated_at = now

            existing_entries = list(
                WorkoutExercise.objects.filter(workout_id=workout_id).order_by(
                    "position"
                )
            )
            entry_by_exercise = {
                entry.exercise_id: entry for entry in existing_entries
            }
            next_entry_position = max(
                (entry.position for entry in existing_entries), default=0
            )
            new_entries: list[dict] = []
            for item in bundle["exercises"]:
                original = as_str(item["raw"].get("exerciseId"))
                exercise_id = remap.get(original, original)
                raw = item["raw"]
                incoming_snapshot = raw.get("exerciseSnapshot")
                provided_snapshot = (
                    dict(incoming_snapshot)
                    if isinstance(incoming_snapshot, Mapping)
                    else None
                )
                existing_entry = entry_by_exercise.get(exercise_id)
                if existing_entry is not None:
                    if isinstance(existing_entry, WorkoutExercise):
                        target_snapshot = None
                        if provided_snapshot is not None:
                            if existing_entry.snapshot != provided_snapshot:
                                target_snapshot = provided_snapshot
                        elif not isinstance(existing_entry.snapshot, Mapping):
                            target_snapshot = derived_snapshots.get(exercise_id)
                        if (
                            target_snapshot is not None
                            and target_snapshot != existing_entry.snapshot
                        ):
                            WorkoutExercise.objects.filter(
                                id=existing_entry.id
                            ).update(snapshot=target_snapshot)
                            existing_entry.snapshot = target_snapshot
                    continue
                next_entry_position += 1
                candidate = item.get("id")
                entry_id = ""
                if (
                    isinstance(candidate, str)
                    and candidate != ""
                    and candidate not in known_entry_ids
                ):
                    entry_id = candidate
                else:
                    entry_id = public_uuid()
                known_entry_ids.add(entry_id)
                position = next_entry_position
                if "position" in raw and raw.get("position") is not None:
                    value, ok = as_int(raw.get("position"))
                    if ok:
                        position = value
                snapshot = (
                    provided_snapshot
                    if provided_snapshot is not None
                    else derived_snapshots.get(exercise_id)
                )
                new_entry = {
                    "id": entry_id,
                    "workout_id": workout_id,
                    "exercise_id": exercise_id,
                    "position": position,
                    "snapshot": snapshot,
                    "created_at": now,
                    "updated_at": now,
                }
                new_entries.append(new_entry)
                entry_by_exercise[exercise_id] = new_entry
            for new_entry in new_entries:
                if not WorkoutExercise.objects.filter(id=new_entry["id"]).exists():
                    WorkoutExercise.objects.create(
                        id=new_entry["id"],
                        workout_id=new_entry["workout_id"],
                        exercise_id=new_entry["exercise_id"],
                        position=new_entry["position"],
                        snapshot=new_entry.get("snapshot"),
                        created_at=new_entry["created_at"],
                        updated_at=new_entry["updated_at"],
                    )

            all_sets = list(
                WorkoutSet.objects.filter(workout_id=workout_id).order_by("position")
            )
            sets_by_exercise: dict[str, list[WorkoutSet]] = {}
            for set_row in all_sets:
                sets_by_exercise.setdefault(set_row.exercise_id, []).append(set_row)

            new_sets: list[dict] = []
            for item in bundle["exercises"]:
                original = as_str(item["raw"].get("exerciseId"))
                exercise_id = remap.get(original, original)
                exercise_sets = list(sets_by_exercise.get(exercise_id, []))
                next_position = max(
                    (set_row.position for set_row in exercise_sets), default=0
                )
                for set_value in item["sets"]:
                    set_id = as_str(set_value.get("id"))
                    if set_id in deleted_set_id_set:
                        continue
                    existing_set = existing_set_by_id.get(set_id)
                    if existing_set is not None and existing_set.deleted_at is not None:
                        continue
                    weight_f, _ = as_float(set_value.get("weight"))
                    reps_f, _ = as_float(set_value.get("reps"))
                    reps_i = int(reps_f)
                    if (
                        existing_set is not None
                        and set_owner_by_id.get(set_id) == uid
                        and existing_set.workout_id == workout_id
                        and existing_set.exercise_id == exercise_id
                    ):
                        same_position = True
                        if (
                            "position" in set_value
                            and set_value.get("position") is not None
                        ):
                            value, ok = as_int(set_value.get("position"))
                            if ok:
                                same_position = value == existing_set.position
                        if (
                            existing_set.weight_kg == weight_f
                            and existing_set.reps == reps_i
                            and same_position
                        ):
                            continue
                        can_apply = True
                        if (
                            "updatedAt" in set_value
                            and set_value.get("updatedAt") is not None
                        ):
                            value, ok = as_float(set_value.get("updatedAt"))
                            if ok:
                                can_apply = value >= float(existing_set.updated_at)
                        if can_apply:
                            position = existing_set.position
                            if (
                                "position" in set_value
                                and set_value.get("position") is not None
                            ):
                                value, ok = as_int(set_value.get("position"))
                                if ok:
                                    position = value
                            updated_at = int_or_now(set_value.get("updatedAt"), now)
                            WorkoutSet.objects.filter(id=existing_set.id).update(
                                position=position,
                                weight_kg=weight_f,
                                reps=reps_i,
                                updated_at=updated_at,
                            )
                            existing_set.position = position
                            existing_set.weight_kg = weight_f
                            existing_set.reps = reps_i
                            existing_set.updated_at = updated_at
                        continue
                    created_at = int_or_now(set_value.get("createdAt"), now)
                    updated_at = int_or_now(set_value.get("updatedAt"), now)
                    if existing_set is not None:
                        next_position += 1
                        new_sets.append(
                            {
                                "id": deterministic_id(
                                    "set",
                                    uid,
                                    workout_id,
                                    set_id,
                                    js_number_string(set_value.get("weight")),
                                    js_number_string(set_value.get("reps")),
                                ),
                                "workout_id": workout_id,
                                "exercise_id": exercise_id,
                                "position": next_position,
                                "weight_kg": weight_f,
                                "reps": reps_i,
                                "created_at": created_at,
                                "updated_at": updated_at,
                            }
                        )
                        continue
                    next_position += 1
                    position = next_position
                    if "position" in set_value and set_value.get("position") is not None:
                        value, ok = as_int(set_value.get("position"))
                        if ok:
                            position = value
                    new_sets.append(
                        {
                            "id": set_id,
                            "workout_id": workout_id,
                            "exercise_id": exercise_id,
                            "position": position,
                            "weight_kg": weight_f,
                            "reps": reps_i,
                            "created_at": created_at,
                            "updated_at": updated_at,
                        }
                    )
            for new_set in new_sets:
                if not WorkoutSet.objects.filter(id=new_set["id"]).exists():
                    WorkoutSet.objects.create(
                        id=new_set["id"],
                        workout_id=new_set["workout_id"],
                        exercise_id=new_set["exercise_id"],
                        position=new_set["position"],
                        weight_kg=new_set["weight_kg"],
                        reps=new_set["reps"],
                        created_at=new_set["created_at"],
                        updated_at=new_set["updated_at"],
                        deleted_at=None,
                    )

        for exercise_id in unique_strings(_string_list(data.get("deletedExerciseIds"))):
            Exercise.objects.filter(
                id=exercise_id, owner_id=uid, is_active=True
            ).update(is_active=False, updated_at=now_ms())
    return None


def get_sync_state(user_id, *, include_deleted: bool = True) -> dict:
    """Full training sync state (workouts, custom exercises, syncedAt)."""
    uid = user_id_of(user_id)
    workout_queryset = Workout.objects.filter(user_id=uid)
    if not include_deleted:
        workout_queryset = workout_queryset.filter(deleted_at__isnull=True)
    workout_rows = list(workout_queryset.order_by("date", "created_at"))

    custom_rows = list_custom_exercises(uid)
    bundles = assemble_bundles(uid, workout_rows, include_deleted)

    custom_ids = [row.id for row in custom_rows]
    secondary = load_secondary_groups(custom_ids)
    ref_rows = load_exercise_rows(custom_ids, uid)

    custom_exercises = []
    for row in custom_rows:
        ref_row = ref_rows.get(row.id)
        if ref_row is not None:
            ref = to_exercise_ref(ref_row, secondary.get(row.id, []))
        else:
            target = None
            if row.target_id:
                target = {"id": row.target_id, "label_ru": row.target_id}
            ref = {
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
                "category": {
                    "id": row.category_id,
                    "label_ru": row.category_id,
                },
                "target": target,
            }
        secondary_ids = [item["id"] for item in secondary.get(row.id, [])]
        target_out = row.target_id or ""
        value = {
            "id": row.id,
            "source": "custom",
            "name": row.name_en,
            "nameRu": row.name_ru,
            "category": row.category_id,
            "equipment": row.equipment_id,
            "target": target_out,
            "muscleGroup": row.primary_muscle_group_id,
            "secondaryMuscles": secondary_ids,
            "instructionStepsRu": parse_instructions(row.instructions_ru),
            "isActive": row.is_active,
            "searchText": row.search_text,
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
            "exerciseRef": ref,
        }
        if row.dataset_id:
            value["datasetId"] = row.dataset_id
        if row.media_url:
            value["mediaUrl"] = row.media_url
        if row.attribution:
            value["attribution"] = row.attribution
        custom_exercises.append(value)

    return {
        "workouts": bundles,
        "customExercises": custom_exercises,
        "syncedAt": now_ms(),
    }


def sync_training(user_id, payload: Mapping) -> dict:
    """Apply a training sync payload and return the full training sync state."""
    apply_sync_training(user_id, payload)
    return get_sync_state(user_id)


# Compatibility aliases for sync/MCP adapters.
apply_training_sync = apply_sync_training
get_training_sync_state = get_sync_state
training_sync_state = get_sync_state
get_full_sync_state = get_sync_state
