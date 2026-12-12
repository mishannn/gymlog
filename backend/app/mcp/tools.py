from __future__ import annotations

from typing import Annotated, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent
from pydantic import BaseModel, Field

from ..db import get_session_factory
from ..errors import ToolError, error_result
from ..services.audit import (
    profile_snapshot,
    record_audit,
    set_snapshot,
    undo_last_change,
)
from ..services.exercises import (
    create_custom_exercise,
    get_exercise_card,
    get_exercise_facets,
    list_equipment_values,
    list_exercise_categories,
    list_muscle_groups,
    search_exercises,
)
from ..services.idempotency import require_request_id, with_idempotency
from ..services.oauth import SCOPES
from ..services.pending import consume_confirm_token, create_delete_workout_confirm
from ..services.workouts import (
    append_sets,
    delete_set,
    get_context,
    get_exercise_history,
    get_week_summary,
    get_workout,
    list_workouts,
    log_workout,
    soft_delete_workout,
    update_profile,
    update_set,
    workout_snapshot,
)

READ_SCOPE = SCOPES["read"]
WRITE_SCOPE = SCOPES["write"]


class SetInput(BaseModel):
    weight: Annotated[float, Field(ge=0, le=500, description="Weight in kg")]
    reps: Annotated[int, Field(ge=1, le=100, description="Number of reps")]


class LogExerciseInput(BaseModel):
    exercise: Annotated[str, Field(description="Exercise id or name")]
    sets: Annotated[list[SetInput], Field(min_length=1)]


def _identity() -> tuple[str, str | None, set[str]]:
    token = get_access_token()
    if token is None or not token.subject:
        raise ToolError("UNAUTHORIZED", "MCP request without user identity.")
    scopes = set(token.scopes or [])
    return token.subject, token.client_id, scopes


def _ensure_scope(scope: str) -> tuple[str, str | None]:
    user_id, client_id, scopes = _identity()
    if scope not in scopes:
        raise ToolError("FORBIDDEN", f"Missing required scope {scope}")
    return user_id, client_id


def _result(payload: dict, is_error: bool = False) -> CallToolResult:
    text = __import__("json").dumps(payload, ensure_ascii=False)
    return CallToolResult(
        content=[TextContent(text=text)],
        structuredContent=payload,
        isError=is_error,
    )


async def _safe(fn):
    try:
        return _result(await fn())
    except ToolError as error:
        return _result(error.to_json(), True)
    except Exception as error:  # pragma: no cover - defensive
        return _result(error_result(error), True)


async def _write(user_id: str, tool: str, request_id: object, fn):
    request_id = require_request_id(request_id)
    factory = get_session_factory()
    async with factory() as session:
        try:
            result = await with_idempotency(
                session, user_id, request_id, tool, lambda: fn(session)
            )
            await session.commit()
            return result
        except ToolError:
            await session.rollback()
            raise
        except Exception:
            await session.rollback()
            raise


def register_tools(server: MCPServer) -> None:
    @server.tool(
        "get_exercise_facets",
        title="Exercise vocabulary",
        description=(
            "Return all muscle groups, equipment, categories and targets with exercise counts. "
            "Call this first if you do not know the ids for search_exercises."
        ),
    )
    async def get_exercise_facets_tool():
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                facets = await get_exercise_facets(session, user_id)
                await session.commit()
                return {"ok": True, **facets}

        return await _safe(run)

    @server.tool(
        "list_muscle_groups",
        title="Muscle groups",
        description="List the 11 canonical muscle groups. include_counts=true adds the exercise count.",
    )
    async def list_muscle_groups_tool(include_counts: bool = False):
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                items = await list_muscle_groups(session, user_id, include_counts)
                await session.commit()
                return {"ok": True, "items": items}

        return await _safe(run)

    @server.tool(
        "list_equipment",
        title="Equipment",
        description="List equipment with Russian labels. kind filters free_weight, machine, bodyweight, cardio, other.",
    )
    async def list_equipment_tool(
        kind: Literal["free_weight", "machine", "bodyweight", "cardio", "other"] | None = None,
    ):
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                items = await list_equipment_values(session, kind)
                await session.commit()
                return {"ok": True, "items": items}

        return await _safe(run)

    @server.tool(
        "list_exercise_categories",
        title="Exercise categories",
        description="List the 10 dataset categories with Russian labels.",
    )
    async def list_exercise_categories_tool():
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                items = await list_exercise_categories(session)
                await session.commit()
                return {"ok": True, "items": items}

        return await _safe(run)

    @server.tool(
        "search_exercises",
        title="Search exercises",
        description=(
            "Find exercises by name and/or filters. Filters accept an id or a Russian label. "
            "Call get_exercise_facets first if you do not know a group or equipment id."
        ),
    )
    async def search_exercises_tool(
        query: str | None = None,
        muscle_group: str | None = None,
        equipment: str | None = None,
        category: str | None = None,
        target: str | None = None,
        include_secondary: bool | None = None,
        limit: Annotated[int, Field(ge=1, le=50)] | None = None,
    ):
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                result = await search_exercises(
                    session,
                    user_id,
                    {
                        "query": query,
                        "muscle_group": muscle_group,
                        "equipment": equipment,
                        "category": category,
                        "target": target,
                        "include_secondary": include_secondary,
                        "limit": limit,
                    },
                )
                await session.commit()
                return result

        return await _safe(run)

    @server.tool(
        "get_exercise",
        title="Exercise card",
        description=(
            "Full card: instructions, media, all groups, history, PR and e1RM. "
            "Use after search_exercises."
        ),
    )
    async def get_exercise_tool(exercise_id: str | None = None, name: str | None = None):
        _ensure_scope(READ_SCOPE)

        async def run():
            value = exercise_id or name
            if not value:
                raise ToolError("INVALID_INPUT", "Provide exercise_id or name.")
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                card = await get_exercise_card(session, user_id, value)
                await session.commit()
                return {"ok": True, "exercise": card}

        return await _safe(run)

    @server.tool(
        "get_context",
        title="User context",
        description=(
            "Profile, local date, weekly totals and the latest workout. Call at the start of a conversation."
        ),
    )
    async def get_context_tool():
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                result = await get_context(session, user_id)
                await session.commit()
                return result

        return await _safe(run)

    @server.tool(
        "get_workout",
        title="Workout",
        description="Workout with exercises and sets by id or date (YYYY-MM-DD).",
    )
    async def get_workout_tool(
        id: str | None = None, date: Annotated[str | None, Field(description="YYYY-MM-DD")] = None
    ):
        _ensure_scope(READ_SCOPE)

        async def run():
            if not id and not date:
                raise ToolError("INVALID_INPUT", "Provide id or date.")
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                workout = await get_workout(session, user_id, {"id": id, "date": date})
                await session.commit()
                return {"ok": True, "workout": workout}

        return await _safe(run)

    @server.tool(
        "list_workouts",
        title="Workout history",
        description="Workout summaries for a period. Returns exercises as ExerciseRef without duplicates.",
    )
    async def list_workouts_tool(
        from_date: Annotated[str | None, Field(description="YYYY-MM-DD")] = None,
        to: Annotated[str | None, Field(description="YYYY-MM-DD")] = None,
        limit: Annotated[int, Field(ge=1, le=100)] | None = None,
    ):
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                result = await list_workouts(
                    session, user_id, {"from": from_date, "to": to, "limit": limit}
                )
                await session.commit()
                return result

        return await _safe(run)

    @server.tool(
        "get_exercise_history",
        title="Exercise history",
        description=(
            "History of a single exercise: PR, e1RM, sessions. Use get_exercise for instructions and GIFs."
        ),
    )
    async def get_exercise_history_tool(
        exercise: str, limit: Annotated[int, Field(ge=1, le=50)] | None = None
    ):
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                result = await get_exercise_history(
                    session, user_id, exercise, limit or 10
                )
                await session.commit()
                return result

        return await _safe(run)

    @server.tool(
        "get_week_summary",
        title="Week summary",
        description="Volume, sets and workouts broken down by muscle group and equipment.",
    )
    async def get_week_summary_tool(
        from_date: Annotated[str | None, Field(description="YYYY-MM-DD")] = None,
        to: Annotated[str | None, Field(description="YYYY-MM-DD")] = None,
    ):
        _ensure_scope(READ_SCOPE)

        async def run():
            factory = get_session_factory()
            async with factory() as session:
                user_id, _client, _scopes = _identity()
                result = await get_week_summary(
                    session, user_id, {"from": from_date, "to": to}
                )
                await session.commit()
                return result

        return await _safe(run)

    @server.tool(
        "log_workout",
        title="Log workout",
        description=(
            "Create a workout with exercises and sets. request_id is required and makes retries safe."
        ),
    )
    async def log_workout_tool(
        request_id: str,
        exercises: Annotated[list[LogExerciseInput], Field(min_length=1)],
        date: Annotated[str | None, Field(description="YYYY-MM-DD; defaults to today in the timezone")] = None,
        note: str | None = None,
    ):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                response = await log_workout(
                    session,
                    user_id,
                    {
                        "date": date,
                        "note": note,
                        "exercises": [item.model_dump() for item in exercises],
                    },
                )
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="log_workout",
                    args={"request_id": request_id, "date": date, "note": note, "exercises": [item.model_dump() for item in exercises]},
                    result_summary=f"workout {response['workout']['workout']['id']}",
                    before=None,
                    after={"kind": "workout", "workout": response["workout"]},
                )
                return response

            return await _write(user_id, "log_workout", request_id, action)

        return await _safe(run)

    @server.tool(
        "append_sets",
        title="Append sets",
        description="Append sets to an existing workout. request_id is required.",
    )
    async def append_sets_tool(
        request_id: str,
        workout_id: str,
        exercise: str,
        sets: Annotated[list[SetInput], Field(min_length=1)],
    ):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                before = await workout_snapshot(session, user_id, workout_id)
                response = await append_sets(
                    session,
                    user_id,
                    {
                        "workout_id": workout_id,
                        "exercise": exercise,
                        "sets": [item.model_dump() for item in sets],
                    },
                )
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="append_sets",
                    args={"request_id": request_id, "workout_id": workout_id, "exercise": exercise, "sets": [item.model_dump() for item in sets]},
                    result_summary=f"workout {workout_id}",
                    before={"kind": "workout", "workout": before} if before else None,
                    after={"kind": "workout", "workout": response["workout"]},
                )
                return response

            return await _write(user_id, "append_sets", request_id, action)

        return await _safe(run)

    @server.tool(
        "update_set",
        title="Update set",
        description="Update a set's weight and/or reps. request_id is required.",
    )
    async def update_set_tool(
        request_id: str,
        set_id: str,
        weight: Annotated[float | None, Field(ge=0, le=500)] = None,
        reps: Annotated[int | None, Field(ge=1, le=100)] = None,
    ):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                before = await set_snapshot(session, user_id, set_id)
                response = await update_set(
                    session,
                    user_id,
                    {"set_id": set_id, "weight": weight, "reps": reps},
                )
                after = await set_snapshot(session, user_id, set_id)
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="update_set",
                    args={"request_id": request_id, "set_id": set_id, "weight": weight, "reps": reps},
                    result_summary=f"set {set_id}",
                    before=before,
                    after=after,
                )
                return response

            return await _write(user_id, "update_set", request_id, action)

        return await _safe(run)

    @server.tool(
        "delete_set",
        title="Delete set",
        description="Soft-delete a set. request_id is required.",
    )
    async def delete_set_tool(request_id: str, set_id: str):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                before = await set_snapshot(session, user_id, set_id)
                response = await delete_set(session, user_id, set_id)
                after = await set_snapshot(session, user_id, set_id)
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="delete_set",
                    args={"request_id": request_id, "set_id": set_id},
                    result_summary=f"set {set_id}",
                    before=before,
                    after=after,
                )
                return response

            return await _write(user_id, "delete_set", request_id, action)

        return await _safe(run)

    @server.tool(
        "delete_workout",
        title="Delete workout",
        description=(
            "Two-step deletion: without confirm_token returns a preview and a one-time token "
            "valid for 5 minutes; with the token it deletes."
        ),
    )
    async def delete_workout_tool(
        request_id: str, workout_id: str, confirm_token: str | None = None
    ):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                if not confirm_token:
                    preview = await workout_snapshot(session, user_id, workout_id)
                    if preview is None:
                        raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
                    confirm = await create_delete_workout_confirm(
                        session, user_id, workout_id
                    )
                    return {
                        "ok": True,
                        "requires_confirmation": True,
                        "preview": preview,
                        "confirm_token": confirm["token"],
                        "expires_at": confirm["expiresAt"],
                        "hint": "Show the preview to the user. To proceed, call delete_workout with confirm_token.",
                    }
                payload = await consume_confirm_token(
                    session, user_id, confirm_token, "delete_workout"
                )
                if payload.get("workoutId") != workout_id:
                    raise ToolError(
                        "CONFIRM_INVALID", "The token was issued for a different workout."
                    )
                before = await workout_snapshot(session, user_id, workout_id)
                response = await soft_delete_workout(session, user_id, workout_id)
                after = await workout_snapshot(session, user_id, workout_id)
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="delete_workout",
                    args={"request_id": request_id, "workout_id": workout_id, "confirm_token": confirm_token},
                    result_summary=f"workout {workout_id}",
                    before={"kind": "workout", "workout": before} if before else None,
                    after={"kind": "workout", "workout": after} if after else None,
                )
                return {
                    "ok": True,
                    "requires_confirmation": False,
                    "deleted_workout_id": response["workout"]["workout"]["id"],
                    "deleted_at": response["deleted_at"],
                    "workout": response["workout"],
                }

            return await _write(user_id, "delete_workout", request_id, action)

        return await _safe(run)

    @server.tool(
        "create_custom_exercise",
        title="Create custom exercise",
        description=(
            "Create a personal exercise. muscle_group, equipment, category and target accept an id or a Russian label."
        ),
    )
    async def create_custom_exercise_tool(
        request_id: str,
        name: str,
        muscle_group: str,
        equipment: str,
        name_ru: str | None = None,
        category: str | None = None,
        target: str | None = None,
        instructions: list[str] | None = None,
    ):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                created = await create_custom_exercise(
                    session,
                    user_id,
                    {
                        "name": name,
                        "nameRu": name_ru,
                        "muscleGroup": muscle_group,
                        "equipment": equipment,
                        "category": category,
                        "target": target,
                        "instructions": instructions,
                    },
                )
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="create_custom_exercise",
                    args={"request_id": request_id, "name": name, "name_ru": name_ru, "muscle_group": muscle_group, "equipment": equipment, "category": category, "target": target, "instructions": instructions},
                    result_summary=f"exercise {created['id']}",
                    before=None,
                    after={"kind": "exercise", "exerciseId": created["id"]},
                )
                return {"ok": True, "exercise": created["ref"]}

            return await _write(user_id, "create_custom_exercise", request_id, action)

        return await _safe(run)

    @server.tool(
        "set_profile",
        title="Profile settings",
        description="Update experience, mode, workout count, focus groups or timezone.",
    )
    async def set_profile_tool(
        request_id: str,
        experience: Literal["beginner", "intermediate", "advanced"] | None = None,
        mode: Literal["growth", "maintain"] | None = None,
        days_per_week: Annotated[int | None, Field(ge=2, le=6)] = None,
        focus_groups: Annotated[list[str] | None, Field(max_length=3)] = None,
        timezone: str | None = None,
    ):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, client_id, _scopes = _identity()

            async def action(session):
                before = await profile_snapshot(session, user_id)
                profile = await update_profile(
                    session,
                    user_id,
                    {
                        "experience": experience,
                        "mode": mode,
                        "days_per_week": days_per_week,
                        "focus_groups": focus_groups,
                        "timezone": timezone,
                    },
                )
                await record_audit(
                    session,
                    user_id=user_id,
                    client_id=client_id,
                    tool="set_profile",
                    args={"request_id": request_id, "experience": experience, "mode": mode, "days_per_week": days_per_week, "focus_groups": focus_groups, "timezone": timezone},
                    result_summary="profile",
                    before=before,
                    after={"kind": "profile", "profile": profile},
                )
                return {"ok": True, "profile": profile}

            return await _write(user_id, "set_profile", request_id, action)

        return await _safe(run)

    @server.tool(
        "undo_last_change",
        title="Undo last change",
        description="Roll back the last write made through MCP. request_id is required.",
    )
    async def undo_last_change_tool(request_id: str):
        _ensure_scope(WRITE_SCOPE)

        async def run():
            user_id, _client, _scopes = _identity()

            async def action(session):
                return await undo_last_change(session, user_id)

            return await _write(user_id, "undo_last_change", request_id, action)

        return await _safe(run)
