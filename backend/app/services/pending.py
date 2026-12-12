from __future__ import annotations

import json
import time
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ToolError
from ..models import PendingAction

TTL_MS = 5 * 60 * 1000


async def create_delete_workout_confirm(
    session: AsyncSession, user_id: str, workout_id: str
) -> dict:
    token = str(uuid.uuid4())
    now = int(time.time() * 1000)
    expires_at = now + TTL_MS
    session.add(
        PendingAction(
            id=token,
            user_id=user_id,
            action="delete_workout",
            payload_json=json.dumps({"workoutId": workout_id}),
            expires_at=expires_at,
            consumed_at=None,
        )
    )
    await session.flush()
    return {"token": token, "expiresAt": expires_at}


async def consume_confirm_token(
    session: AsyncSession, user_id: str, token: str, action: str
) -> dict:
    row = (
        await session.execute(
            select(PendingAction)
            .where(PendingAction.id == token, PendingAction.user_id == user_id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None or row.action != action:
        raise ToolError("CONFIRM_INVALID", "The confirmation token is invalid.")
    if row.consumed_at:
        raise ToolError("CONFIRM_INVALID", "The confirmation token has already been used.")
    if row.expires_at < int(time.time() * 1000):
        raise ToolError("CONFIRM_EXPIRED", "The confirmation token has expired (TTL 5 minutes).")
    consumed = await session.execute(
        update(PendingAction)
        .where(PendingAction.id == token, PendingAction.consumed_at.is_(None))
        .values(consumed_at=int(time.time() * 1000))
        .returning(PendingAction.id)
    )
    if consumed.first() is None:
        raise ToolError("CONFIRM_INVALID", "The confirmation token has already been used.")
    return json.loads(row.payload_json)
