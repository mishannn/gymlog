from __future__ import annotations

import json
import time
import uuid
from typing import Any

from sqlalchemy import delete, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ToolError
from ..models import (
    Exercise,
    ExerciseAlias,
    ExerciseSecondaryMuscleGroup,
    McpAudit,
    SetEntry,
    UserProfile,
    Workout,
    WorkoutExercise,
)


async def record_audit(
    session: AsyncSession,
    *,
    user_id: str,
    client_id: str | None,
    tool: str,
    args: Any,
    result_summary: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    session.add(
        McpAudit(
            id=str(uuid.uuid4()),
            user_id=user_id,
            client_id=client_id,
            tool=tool,
            args_json=json.dumps(args or {}, ensure_ascii=False),
            result_summary=result_summary,
            before_json=json.dumps(before, ensure_ascii=False) if before else None,
            after_json=json.dumps(after, ensure_ascii=False) if after else None,
            created_at=int(time.time() * 1000),
        )
    )


async def set_snapshot(session: AsyncSession, user_id: str, set_id: str) -> dict | None:
    row = (
        await session.execute(
            select(SetEntry)
            .join(Workout, SetEntry.workout_id == Workout.id)
            .where(SetEntry.id == set_id, Workout.user_id == user_id)
            .limit(1)
        )
    ).scalar_one_or_none()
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


async def profile_snapshot(session: AsyncSession, user_id: str) -> dict | None:
    row = await session.get(UserProfile, user_id)
    if row is None:
        return None
    return {
        "kind": "profile",
        "profile": {
            "userId": row.user_id,
            "timezone": row.timezone,
            "units": row.units,
            "experience": row.experience,
            "mode": row.mode,
            "daysPerWeek": row.days_per_week,
            "focusGroups": json.loads(row.focus_groups),
            "createdAt": row.created_at,
            "updatedAt": row.updated_at,
        },
    }


async def _restore_workout(
    session: AsyncSession, user_id: str, snapshot: dict
) -> None:
    workout_id = snapshot["workout"]["id"]
    owner = (
        await session.execute(
            select(Workout).where(Workout.id == workout_id, Workout.user_id == user_id).limit(1)
        )
    ).scalar_one_or_none()
    if owner is None:
        raise ToolError("WORKOUT_NOT_FOUND", "Cannot undo: workout not found.")
    await session.execute(delete(SetEntry).where(SetEntry.workout_id == workout_id))
    await session.execute(
        delete(WorkoutExercise).where(WorkoutExercise.workout_id == workout_id)
    )
    values = snapshot["workout"]
    owner.date = values["date"]
    owner.start_time = values.get("startTime")
    owner.end_time = values.get("endTime")
    owner.note = values.get("note")
    owner.created_at = values["createdAt"]
    owner.updated_at = values["updatedAt"]
    owner.deleted_at = values.get("deletedAt")
    owner.source = values["source"]
    for item in snapshot["exercises"]:
        session.add(
            WorkoutExercise(
                id=str(uuid.uuid4()),
                workout_id=workout_id,
                exercise_id=item["exerciseId"],
                position=item["position"],
                created_at=values["createdAt"],
                updated_at=values["updatedAt"],
            )
        )
        for set_value in item["sets"]:
            session.add(
                SetEntry(
                    id=set_value["id"],
                    workout_id=workout_id,
                    exercise_id=item["exerciseId"],
                    position=set_value["position"],
                    weight_kg=set_value["weight"],
                    reps=set_value["reps"],
                    created_at=set_value["createdAt"],
                    updated_at=set_value["updatedAt"],
                    deleted_at=set_value.get("deletedAt"),
                )
            )


async def _hard_delete_workout(
    session: AsyncSession, user_id: str, workout_id: str
) -> None:
    owner = (
        await session.execute(
            select(Workout.id).where(Workout.id == workout_id, Workout.user_id == user_id).limit(1)
        )
    ).scalar_one_or_none()
    if owner is None:
        return
    await session.execute(delete(SetEntry).where(SetEntry.workout_id == workout_id))
    await session.execute(
        delete(WorkoutExercise).where(WorkoutExercise.workout_id == workout_id)
    )
    await session.execute(delete(Workout).where(Workout.id == workout_id))


async def _restore_set(session: AsyncSession, snapshot: dict) -> None:
    row = await session.get(SetEntry, snapshot["id"])
    if row:
        row.workout_id = snapshot["workoutId"]
        row.exercise_id = snapshot["exerciseId"]
        row.position = snapshot["position"]
        row.weight_kg = snapshot["weight"]
        row.reps = snapshot["reps"]
        row.created_at = snapshot["createdAt"]
        row.updated_at = snapshot["updatedAt"]
        row.deleted_at = snapshot.get("deletedAt")
    else:
        session.add(
            SetEntry(
                id=snapshot["id"],
                workout_id=snapshot["workoutId"],
                exercise_id=snapshot["exerciseId"],
                position=snapshot["position"],
                weight_kg=snapshot["weight"],
                reps=snapshot["reps"],
                created_at=snapshot["createdAt"],
                updated_at=snapshot["updatedAt"],
                deleted_at=snapshot.get("deletedAt"),
            )
        )


async def undo_last_change(session: AsyncSession, user_id: str) -> dict[str, Any]:
    row = (
        await session.execute(
            select(McpAudit)
            .where(
                McpAudit.user_id == user_id,
                McpAudit.tool != "undo_last_change",
                or_(McpAudit.result_summary.is_(None), McpAudit.result_summary != "undone"),
            )
            .order_by(desc(McpAudit.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        raise ToolError("NOT_FOUND", "There are no MCP changes to undo.")
    before = json.loads(row.before_json) if row.before_json else None
    after = json.loads(row.after_json) if row.after_json else None
    target = after or before
    if target is None:
        raise ToolError("NOT_FOUND", "The last change has no snapshot to undo.")

    if target["kind"] == "workout":
        if not before:
            await _hard_delete_workout(session, user_id, target["workout"]["workout"]["id"])
        elif before["kind"] == "workout":
            await _restore_workout(session, user_id, before["workout"])
    elif target["kind"] == "set":
        if not before:
            await session.execute(delete(SetEntry).where(SetEntry.id == target["set"]["id"]))
        elif before["kind"] == "set":
            await _restore_set(session, before["set"])
    elif target["kind"] == "exercise":
        exercise_id = target["exerciseId"]
        used = (
            await session.execute(
                select(SetEntry.id).where(SetEntry.exercise_id == exercise_id).limit(1)
            )
        ).scalar_one_or_none()
        if used is not None:
            await session.execute(
                Exercise.__table__.update()
                .where(Exercise.id == exercise_id, Exercise.owner_id == user_id)
                .values(is_active=False, updated_at=int(time.time() * 1000))
            )
        else:
            await session.execute(
                delete(ExerciseAlias).where(ExerciseAlias.exercise_id == exercise_id)
            )
            await session.execute(
                delete(ExerciseSecondaryMuscleGroup).where(
                    ExerciseSecondaryMuscleGroup.exercise_id == exercise_id
                )
            )
            await session.execute(
                delete(Exercise).where(
                    Exercise.id == exercise_id, Exercise.owner_id == user_id
                )
            )
    elif target["kind"] == "profile" and before and before["kind"] == "profile":
        profile = before["profile"]
        user_profile = await session.get(UserProfile, user_id)
        if user_profile:
            user_profile.timezone = profile["timezone"]
            user_profile.units = profile["units"]
            user_profile.experience = profile["experience"]
            user_profile.mode = profile["mode"]
            user_profile.days_per_week = profile["daysPerWeek"]
            user_profile.focus_groups = json.dumps(profile["focusGroups"])
            user_profile.created_at = profile["createdAt"]
            user_profile.updated_at = profile["updatedAt"]

    row.result_summary = "undone"
    await session.flush()
    return {
        "ok": True,
        "undone_tool": row.tool,
        "undone_at": row.created_at,
        "kind": target["kind"],
    }
