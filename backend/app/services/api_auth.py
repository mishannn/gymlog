from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..errors import ApiAuthError
from ..services.oauth import verify_access_token


async def authenticate_api(
    request: Request,
    session: AsyncSession,
    *,
    audience: str,
    required_scopes: list[str] | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        raise ApiAuthError(401, "Bearer access token required.", "Bearer")
    token = header[7:].strip()
    if not token:
        raise ApiAuthError(401, "Empty access token.", "Bearer")
    return await verify_access_token(
        session,
        token,
        audience=audience,
        required_scopes=required_scopes,
        settings=settings,
    )
