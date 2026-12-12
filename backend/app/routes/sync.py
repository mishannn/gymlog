from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..errors import ToolError
from ..http import json_error
from ..services.api_auth import authenticate_api
from ..services.oauth import SCOPES
from ..services.sync import get_sync_state, sync_all

router = APIRouter()
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024


def _validate_shape(payload: dict) -> None:
    if not isinstance(payload, dict):
        raise ToolError("INVALID_INPUT", "Invalid JSON body.")
    workouts = payload.get("workouts")
    if not isinstance(workouts, list) or len(workouts) > 5000:
        raise ToolError("INVALID_INPUT", "workouts must be an array of at most 5000 items.")
    for bundle in workouts:
        if not isinstance(bundle, dict):
            raise ToolError("INVALID_INPUT", "Invalid workout bundle.")
        exercises = bundle.get("exercises")
        if not isinstance(exercises, list) or len(exercises) > 200:
            raise ToolError("INVALID_INPUT", "exercises must be an array of at most 200 items.")
        for item in exercises:
            if not isinstance(item, dict) or not isinstance(item.get("sets"), list) or len(item["sets"]) > 500:
                raise ToolError("INVALID_INPUT", "sets must be an array of at most 500 items.")
    for key in ("deletedWorkoutIds", "deletedSetIds", "deletedExerciseIds"):
        value = payload.get(key)
        if value is not None and (
            not isinstance(value, list)
            or len(value) > 5000
            or not all(isinstance(item, str) and 1 <= len(item) <= 200 for item in value)
        ):
            raise ToolError("INVALID_INPUT", f"{key} must be an array of ids.")
    custom = payload.get("customExercises")
    if custom is not None and (
        not isinstance(custom, list) or len(custom) > 5000
    ):
        raise ToolError("INVALID_INPUT", "customExercises must be an array of at most 5000 items.")


@router.get("/api/sync")
async def pull_sync(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    identity = await authenticate_api(
        request,
        session,
        audience=settings.api_resource,
        required_scopes=[SCOPES["read"]],
    )
    state = await get_sync_state(session, identity["userId"])
    await session.commit()
    return state


@router.post("/api/sync")
async def push_sync(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > settings.max_sync_payload_bytes:
        return json_error(413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
    identity = await authenticate_api(
        request,
        session,
        audience=settings.api_resource,
        required_scopes=[SCOPES["write"]],
    )
    raw = await request.body()
    if len(raw) > settings.max_sync_payload_bytes:
        return json_error(413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
    try:
        payload = json.loads(raw)
    except ValueError:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    _validate_shape(payload)
    state = await sync_all(session, identity["userId"], payload)
    await session.commit()
    return state
