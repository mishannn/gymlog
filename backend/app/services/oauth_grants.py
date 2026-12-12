from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..errors import ToolError
from ..models import User
from .accounts import user_may_sign_in
from .oauth import (
    consume_authorization_code,
    create_id_token,
    create_access_token,
    create_refresh_token,
    find_refresh_token,
    get_client,
)


async def grant_authorization_code(
    session: AsyncSession,
    *,
    code: str,
    client_id: str,
    redirect_uri: str,
    code_verifier: str,
    settings: Settings,
) -> dict:
    client = await get_client(session, client_id)
    if client is None or client.disabled:
        raise ToolError("INVALID_CLIENT", "Unknown client.")
    row = await consume_authorization_code(
        session,
        code=code,
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_verifier=code_verifier,
    )
    user = await session.get(User, row.user_id)
    if user is None or not await user_may_sign_in(session, user):
        raise ToolError("INVALID_GRANT", "The account is not available.")
    resource = (row.resources or [settings.mcp_resource])[0]
    scopes = list(row.scopes or [])
    access = await create_access_token(
        session,
        user=user,
        client_id=client_id,
        scopes=scopes,
        resource=resource,
        session_id=row.session_id,
        auth_code_id=row.id,
        settings=settings,
    )
    payload = {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": settings.access_token_ttl_seconds,
        "scope": " ".join(scopes),
    }
    if "openid" in scopes:
        payload["id_token"] = await create_id_token(
            session, user=user, client_id=client_id, settings=settings
        )
    if "offline_access" in scopes:
        refresh, _row = await create_refresh_token(
            session,
            user=user,
            client_id=client_id,
            scopes=scopes,
            resource=resource,
            session_id=row.session_id,
            auth_code_id=row.id,
            settings=settings,
        )
        payload["refresh_token"] = refresh
    return payload


async def grant_refresh_token(
    session: AsyncSession,
    *,
    refresh_token: str,
    client_id: str,
    settings: Settings,
) -> dict:
    client = await get_client(session, client_id)
    if client is None or client.disabled:
        raise ToolError("INVALID_CLIENT", "Unknown client.")
    row = await find_refresh_token(session, refresh_token)
    if row is None or row.client_id != client_id:
        raise ToolError("INVALID_GRANT", "The refresh token is invalid.")
    now = datetime.now(UTC)
    if row.rotation_replay_response and row.rotation_replay_expires_at:
        replay_expires = row.rotation_replay_expires_at
        if replay_expires.tzinfo is None:
            replay_expires = replay_expires.replace(tzinfo=UTC)
        if replay_expires > now:
            return json.loads(row.rotation_replay_response)
    if row.revoked is not None:
        raise ToolError("INVALID_GRANT", "The refresh token is invalid.")
    if row.expires_at:
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if expires <= now:
            raise ToolError("INVALID_GRANT", "The refresh token has expired.")
    user = await session.get(User, row.user_id)
    if user is None or not await user_may_sign_in(session, user):
        raise ToolError("INVALID_GRANT", "The account is not available.")
    resource = (row.resources or [settings.mcp_resource])[0]
    scopes = list(row.scopes or [])
    access = await create_access_token(
        session,
        user=user,
        client_id=client_id,
        scopes=scopes,
        resource=resource,
        session_id=row.session_id,
        refresh_id=row.id,
        settings=settings,
    )
    refresh, _new_row = await create_refresh_token(
        session,
        user=user,
        client_id=client_id,
        scopes=scopes,
        resource=resource,
        session_id=row.session_id,
        settings=settings,
    )
    payload = {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": settings.access_token_ttl_seconds,
        "scope": " ".join(scopes),
        "refresh_token": refresh,
    }
    row.revoked = now
    row.rotated_at = now
    row.rotation_replay_response = json.dumps(payload)
    row.rotation_replay_expires_at = now + timedelta(seconds=60)
    return payload
