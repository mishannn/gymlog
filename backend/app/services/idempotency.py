from __future__ import annotations

import json
import time

from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ToolError
from ..models import IdempotencyKey

PENDING = "__pending__"


def require_request_id(request_id: object) -> str:
    if not isinstance(request_id, str) or not request_id.strip():
        raise ToolError("INVALID_INPUT", "request_id is required for any write tool.")
    return request_id.strip()


async def with_idempotency(
    session: AsyncSession,
    user_id: str,
    request_id: str,
    tool: str,
    fn,
):
    """Serialize a write by ``(user_id, request_id)`` and replay the result."""
    now = int(time.time() * 1000)
    key = await session.get(IdempotencyKey, (user_id, request_id))
    if key is None:
        key = IdempotencyKey(
            user_id=user_id,
            request_id=request_id,
            tool=tool,
            response_json=PENDING,
            created_at=now,
        )
        session.add(key)
        try:
            await session.flush()
        except Exception:
            await session.rollback()
            return await with_idempotency(session, user_id, request_id, tool, fn)

        try:
            result = await fn()
            key.response_json = json.dumps(result, ensure_ascii=False)
            return {**result, "duplicate": False}
        except Exception:
            await session.delete(key)
            await session.flush()
            raise

    if key.tool != tool:
        raise ToolError(
            "DUPLICATE_REQUEST_MISMATCH",
            f"request_id has already been used for {key.tool}.",
        )
    if key.response_json == PENDING:
        if now - key.created_at < 60_000:
            raise ToolError(
                "DUPLICATE_REQUEST_IN_PROGRESS",
                "A request with this request_id is already in progress. Try again later.",
            )
        await session.delete(key)
        await session.flush()
        return await with_idempotency(session, user_id, request_id, tool, fn)
    return {**json.loads(key.response_json), "duplicate": True}
