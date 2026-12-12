from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..errors import ToolError
from ..http import json_error, oauth_error
from ..services.oauth_grants import grant_authorization_code, grant_refresh_token

router = APIRouter()


@router.post("/api/auth/spa/exchange")
async def spa_exchange(request: Request, session: AsyncSession = Depends(get_session)):
    from ..security import client_ip, hash_identifier
    from ..services.rate_limit import (
        check_rate_limit,
        ip_rate_limit_key,
        record_rate_limit_hit,
        reset_rate_limit,
        token_rate_limit_key,
    )

    settings = get_settings()
    try:
        payload = await request.json()
    except Exception:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    code = str(payload.get("code") or "")
    verifier = str(payload.get("code_verifier") or "")
    client_id = str(payload.get("client_id") or "")
    redirect_uri = str(payload.get("redirect_uri") or "")
    if not (code and 43 <= len(verifier) <= 128 and client_id and redirect_uri):
        return json_error(400, "INVALID_INPUT", "Invalid token request.")
    keys = [
        ip_rate_limit_key("token", client_ip(request)),
        token_rate_limit_key(
            "token", hash_identifier(settings.better_auth_secret, code)
        ),
    ]
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        await session.commit()
        response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response
    try:
        result = await grant_authorization_code(
            session,
            code=code,
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_verifier=verifier,
            settings=settings,
        )
        await reset_rate_limit(session, keys)
        await session.commit()
        response = Response(content=json.dumps(result), media_type="application/json")
        response.headers["Cache-Control"] = "no-store"
        return response
    except ToolError as error:
        await session.rollback()
        await record_rate_limit_hit(session, keys)
        await session.commit()
        return oauth_error("invalid_grant", error.message)


@router.post("/api/auth/spa/refresh")
async def spa_refresh(request: Request, session: AsyncSession = Depends(get_session)):
    from ..security import client_ip, hash_identifier
    from ..services.rate_limit import (
        check_rate_limit,
        ip_rate_limit_key,
        record_rate_limit_hit,
        reset_rate_limit,
        token_rate_limit_key,
    )

    settings = get_settings()
    try:
        payload = await request.json()
    except Exception:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    raw = str(payload.get("refresh_token") or "")
    client_id = str(payload.get("client_id") or "")
    if not raw or not client_id:
        return json_error(400, "INVALID_INPUT", "refresh_token and client_id are required.")
    keys = [
        ip_rate_limit_key("token", client_ip(request)),
        token_rate_limit_key(
            "token", hash_identifier(settings.better_auth_secret, raw)
        ),
    ]
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        await session.commit()
        response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response
    try:
        result = await grant_refresh_token(
            session, refresh_token=raw, client_id=client_id, settings=settings
        )
        await reset_rate_limit(session, keys)
        await session.commit()
        response = Response(content=json.dumps(result), media_type="application/json")
        response.headers["Cache-Control"] = "no-store"
        return response
    except ToolError as error:
        await session.rollback()
        await record_rate_limit_hit(session, keys)
        await session.commit()
        return oauth_error("invalid_grant", error.message)
