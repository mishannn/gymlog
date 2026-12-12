from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_settings
from ..db import get_session
from ..deps import optional_user
from ..errors import ToolError
from ..http import json_error, oauth_error
from ..models import OauthConsent
from ..security import (
    clear_session_cookie,
    client_ip,
    hash_identifier,
    set_session_cookie,
    verify_signed_oauth_query,
    with_signed_query,
)
from ..services.accounts import get_session_user, user_may_sign_in
from ..services.oauth import (
    OAUTH_SCOPES,
    authorization_metadata,
    find_refresh_token,
    get_client,
    get_or_create_jwk,
    has_consent,
    issue_authorization_code,
    jwks_document,
    protected_resource_metadata,
    requested_resources,
    resolve_client,
    save_consent,
    validate_scopes,
    verify_userinfo_token,
)
from ..services.rate_limit import (
    check_rate_limit,
    email_rate_limit_key,
    ip_rate_limit_key,
    record_rate_limit_hit,
    reset_rate_limit,
    token_rate_limit_key,
)
from ..templating import render_page

router = APIRouter()


def _query_without_sig(query: str, drop: tuple[str, ...] = ()) -> str:
    pairs = [
        (key, value)
        for key, value in parse_qsl(query, keep_blank_values=True)
        if key != "sig" and key not in drop
    ]
    return urlencode(pairs)


def _scope_list(raw: str | None) -> list[str]:
    return [scope for scope in (raw or "").split(" ") if scope]


def _oauth_error_response(error: str, description: str, status_code: int = 400) -> Response:
    return json_error(status_code, error.upper(), description)


@router.get("/api/auth/jwks")
async def jwks(request: Request):
    # FastAPI injects the session from the app dependency override below.
    from ..db import get_session_factory

    factory = get_session_factory()
    async with factory() as db:
        row = await get_or_create_jwk(db)
        await db.commit()
        return jwks_document(row)


@router.get("/.well-known/oauth-protected-resource/mcp")
async def protected_resource_mcp():
    settings = get_settings()
    return protected_resource_metadata(settings.mcp_resource, settings)


@router.get("/.well-known/oauth-protected-resource/api")
async def protected_resource_api():
    settings = get_settings()
    return protected_resource_metadata(settings.api_resource, settings)


@router.get("/.well-known/oauth-authorization-server/api/auth")
@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
@router.get("/api/auth/.well-known/openid-configuration")
async def authorization_server():
    return authorization_metadata(get_settings())


@router.get("/api/auth/get-session")
async def get_session_route(request: Request, session: AsyncSession = Depends(get_session)):
    found = await get_session_user(session, request.cookies.get("session_token"))
    if found is None:
        return Response(status_code=200, content="null", media_type="application/json")
    auth_session, user = found
    return {
        "session": {
            "id": auth_session.id,
            "expiresAt": auth_session.expires_at.isoformat(),
            "userId": user.id,
        },
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
        },
    }


@router.post("/api/auth/sign-up/email")
async def sign_up_disabled():
    return json_error(403, "SIGN_UP_DISABLED", "Public sign-up is disabled.")


@router.post("/api/auth/oauth2/register")
async def dynamic_registration_disabled():
    return json_error(403, "REGISTRATION_DISABLED", "Dynamic client registration is disabled.")


@router.post("/api/auth/sign-in/email")
async def sign_in_email(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        payload = await request.json()
    else:
        form = await request.form()
        payload = dict(form)
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    keys = [ip_rate_limit_key("login", client_ip(request))]
    if email:
        keys.append(
            email_rate_limit_key(
                "login", hash_identifier(settings.better_auth_secret, email)
            )
        )
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        await session.commit()
        response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response

    from ..services.accounts import get_auth_account, get_user_by_email, verify_password

    user = await get_user_by_email(session, email)
    account = await get_auth_account(session, user.id) if user else None
    valid, needs_rehash = verify_password(password, account.password if account else None)
    if (
        user is None
        or not valid
        or user.banned
        or not await user_may_sign_in(session, user)
    ):
        await record_rate_limit_hit(session, keys)
        await session.commit()
        return json_error(401, "INVALID_CREDENTIALS", "Invalid email or password.")

    if needs_rehash:
        from ..services.accounts import hash_password

        account.password = hash_password(password)
        account.updated_at = datetime.now(UTC)
    from ..services.accounts import create_session

    token = await create_session(session, user, request, settings)
    await reset_rate_limit(session, keys)
    await session.commit()
    response = Response(
        content=json.dumps(
            {
                "token": token,
                "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role},
            }
        ),
        media_type="application/json",
    )
    set_session_cookie(response, token, settings)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/api/auth/sign-out")
async def sign_out(request: Request, session: AsyncSession = Depends(get_session)):
    from ..services.accounts import delete_session

    await delete_session(session, request.cookies.get("session_token"))
    await session.commit()
    response = Response(content='{"ok":true}', media_type="application/json")
    clear_session_cookie(response)
    return response


@router.post("/api/auth/change-password")
async def change_password(request: Request, session: AsyncSession = Depends(get_session)):
    found = await get_session_user(session, request.cookies.get("session_token"))
    if found is None:
        return json_error(401, "UNAUTHORIZED", "A session is required.")
    payload = await request.json()
    current = str(payload.get("currentPassword") or payload.get("current_password") or "")
    new_password = str(payload.get("newPassword") or payload.get("new_password") or "")
    from ..services.accounts import (
        create_session,
        get_auth_account,
        hash_password,
        verify_password,
    )

    account = await get_auth_account(session, found[1].id)
    valid, _ = verify_password(current, account.password if account else None)
    if not valid:
        return json_error(400, "INVALID_INPUT", "Could not change the password.")
    if len(new_password) < 8 or len(new_password) > 200:
        return json_error(400, "INVALID_INPUT", "The password must be between 8 and 200 characters.")
    account.password = hash_password(new_password)
    account.updated_at = datetime.now(UTC)
    # Invalidate other sessions and every OAuth grant, but keep the current one.
    from sqlalchemy import delete

    from ..models import AuthSession, OauthAccessToken, OauthRefreshToken

    others = (
        await session.execute(
            select(AuthSession).where(
                AuthSession.user_id == found[1].id, AuthSession.id != found[0].id
            )
        )
    ).scalars().all()
    for item in others:
        await session.delete(item)
    await session.execute(delete(OauthAccessToken).where(OauthAccessToken.user_id == found[1].id))
    await session.execute(delete(OauthRefreshToken).where(OauthRefreshToken.user_id == found[1].id))
    await session.execute(delete(OauthConsent).where(OauthConsent.user_id == found[1].id))
    await session.delete(found[0])
    token = await create_session(session, found[1], request)
    await session.commit()
    response = Response(content='{"ok":true}', media_type="application/json")
    set_session_cookie(response, token)
    return response


@router.get("/api/auth/oauth2/userinfo")
async def userinfo(request: Request, session: AsyncSession = Depends(get_session)):
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        response = json_error(401, "UNAUTHORIZED", "Bearer access token required.")
        response.headers["WWW-Authenticate"] = "Bearer"
        return response
    try:
        info = await verify_userinfo_token(session, header[7:].strip())
    except Exception as error:
        from ..errors import ApiAuthError

        if isinstance(error, ApiAuthError):
            response = json_error(401, "UNAUTHORIZED", error.message)
            if error.challenge:
                response.headers["WWW-Authenticate"] = error.challenge
            return response
        raise
    await session.commit()
    return info


@router.post("/api/auth/oauth2/revoke")
async def revoke_token(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    raw = str(form.get("token") or "")
    if raw:
        from ..models import OauthAccessToken

        try:
            claims = json.loads(
                __import__("base64").urlsafe_b64decode(
                    raw.split(".")[1] + "=" * (-len(raw.split(".")[1]) % 4)
                )
            )
            jti = str(claims.get("jti") or "")
            row = await session.get(OauthAccessToken, jti)
            if row is not None:
                row.revoked = datetime.now(UTC)
        except Exception:
            refresh = await find_refresh_token(session, raw)
            if refresh is not None:
                refresh.revoked = datetime.now(UTC)
    await session.commit()
    return Response(status_code=200)


@router.get("/api/auth/oauth2/authorize")
async def authorize(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    params = dict(request.query_params)
    client_id = params.get("client_id") or ""
    redirect_uri = params.get("redirect_uri") or ""
    state = params.get("state")
    client = await resolve_client(session, client_id)
    if client is None or client.disabled:
        await session.commit()
        return render_page(
            request,
            "message.html",
            {
                "page_title": "Invalid client",
                "message": "The OAuth client is unknown or disabled.",
            },
            status_code=400,
            locale=request.query_params.get("lang"),
        )
    if redirect_uri not in (client.redirect_uris or []):
        await session.commit()
        return render_page(
            request,
            "message.html",
            {
                "page_title": "Invalid redirect URI",
                "message": "The requested redirect URI is not registered for this client.",
            },
            status_code=400,
            locale=request.query_params.get("lang"),
        )
    try:
        if params.get("response_type") != "code":
            raise ToolError("INVALID_INPUT", "response_type must be code.")
        if not params.get("code_challenge") or (
            params.get("code_challenge_method") or "S256"
        ) != "S256":
            raise ToolError("INVALID_INPUT", "PKCE with S256 is required.")
        scopes = validate_scopes(
            client, _scope_list(params.get("scope")) or list(client.scopes or OAUTH_SCOPES)
        )
        resources = requested_resources(params.get("resource"), settings)
        if resources[0] not in (settings.mcp_resource, settings.api_resource):
            raise ToolError("INVALID_INPUT", "Unknown resource.")
    except ToolError as error:
        await session.commit()
        return RedirectResponse(
            _oauth_error_redirect(redirect_uri, "invalid_request", error.message, state),
            status_code=302,
        )

    found = await optional_user(session, request)
    if found is None or not await user_may_sign_in(session, found.user):
        if params.get("prompt") == "none":
            await session.commit()
            return RedirectResponse(
                _oauth_error_redirect(
                    redirect_uri, "login_required", "Sign-in is required.", state
                ),
                status_code=302,
            )
        query = _query_without_sig(request.url.query, ("sig",))
        await session.commit()
        return RedirectResponse(f"/sign-in?{query}", status_code=302)

    consent = True
    if not client.skip_consent:
        consent = await has_consent(
            session,
            user_id=found.user.id,
            client_id=client.client_id,
            scopes=scopes,
            resources=resources,
        )
    if not consent and params.get("prompt") == "none":
        await session.commit()
        return RedirectResponse(
            _oauth_error_redirect(redirect_uri, "consent_required", "Consent is required.", state),
            status_code=302,
        )
    if not consent and params.get("prompt") != "consent":
        query = _query_without_sig(request.url.query, ("sig",))
        signed = with_signed_query(query, settings.better_auth_secret)
        await session.commit()
        return RedirectResponse(f"/consent?{signed}", status_code=302)
    if not consent and params.get("prompt") == "consent":
        query = _query_without_sig(request.url.query, ("sig",))
        signed = with_signed_query(query, settings.better_auth_secret)
        await session.commit()
        return RedirectResponse(f"/consent?{signed}", status_code=302)

    code, _row = await issue_authorization_code(
        session,
        client_id=client.client_id,
        user_id=found.user.id,
        session_id=found.session.id,
        redirect_uri=redirect_uri,
        scopes=scopes,
        resources=resources,
        code_challenge=params["code_challenge"],
        code_challenge_method="S256",
    )
    await session.commit()
    return RedirectResponse(
        _oauth_success_redirect(redirect_uri, code=code, state=state), status_code=302
    )


def _oauth_success_redirect(redirect_uri: str, *, code: str, state: str | None) -> str:
    separator = "&" if "?" in redirect_uri else "?"
    values = {"code": code}
    if state:
        values["state"] = state
    return f"{redirect_uri}{separator}{urlencode(values)}"


def _oauth_error_redirect(
    redirect_uri: str, error: str, description: str, state: str | None
) -> str:
    from ..services.oauth import oauth_error_redirect

    return oauth_error_redirect(
        redirect_uri, error=error, description=description, state=state
    )


async def consent_decision(
    session: AsyncSession,
    *,
    request: Request,
    oauth_query: str,
    accept: bool,
    user_id: str,
) -> dict:
    settings = get_settings()
    if not verify_signed_oauth_query(oauth_query, settings.better_auth_secret):
        raise ToolError("INVALID_INPUT", "The consent link expired. Start sign-in again.")
    params = dict(parse_qsl(oauth_query, keep_blank_values=True))
    client_id = params.get("client_id") or ""
    redirect_uri = params.get("redirect_uri") or ""
    client = await get_client(session, client_id)
    if client is None or redirect_uri not in (client.redirect_uris or []):
        raise ToolError("INVALID_INPUT", "Invalid OAuth client.")
    state = params.get("state")
    if not accept:
        return {
            "url": _oauth_error_redirect(
                redirect_uri, "access_denied", "The user denied the request.", state
            )
        }
    scopes = validate_scopes(
        client, _scope_list(params.get("scope")) or list(client.scopes or OAUTH_SCOPES)
    )
    resources = requested_resources(params.get("resource"), settings)
    code, _row = await issue_authorization_code(
        session,
        client_id=client_id,
        user_id=user_id,
        session_id=None,
        redirect_uri=redirect_uri,
        scopes=scopes,
        resources=resources,
        code_challenge=params.get("code_challenge") or "",
    )
    await save_consent(
        session,
        user_id=user_id,
        client_id=client_id,
        scopes=scopes,
        resources=resources,
    )
    return {"url": _oauth_success_redirect(redirect_uri, code=code, state=state)}


@router.post("/api/auth/oauth2/consent")
async def oauth_consent(request: Request, session: AsyncSession = Depends(get_session)):
    found = await get_session_user(session, request.cookies.get("session_token"))
    if found is None:
        return json_error(401, "UNAUTHORIZED", "A session is required.")
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        payload = await request.json()
    else:
        payload = dict(await request.form())
    try:
        result = await consent_decision(
            session,
            request=request,
            oauth_query=str(payload.get("oauth_query") or payload.get("oauthQuery") or ""),
            accept=bool(payload.get("accept") in (True, "true", "allow", "1")),
            user_id=found[1].id,
        )
    except ToolError as error:
        await session.commit()
        return json_error(400, "INVALID_INPUT", error.message)
    await session.commit()
    return result


@router.post("/api/auth/oauth2/token")
async def token_endpoint(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    form = await request.form()
    grant_type = str(form.get("grant_type") or "")
    client_id = str(form.get("client_id") or "")
    ip_key = ip_rate_limit_key("token", client_ip(request))
    token_key = (
        token_rate_limit_key(
            "token",
            hash_identifier(
                settings.better_auth_secret,
                str(form.get("refresh_token") or form.get("code") or ""),
            ),
        )
        if (form.get("refresh_token") or form.get("code"))
        else None
    )
    keys = [ip_key] + ([token_key] if token_key else [])
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        await session.commit()
        response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response

    async def fail(error: str, description: str, status: int = 400):
        await session.rollback()
        await record_rate_limit_hit(session, keys)
        await session.commit()
        return oauth_error(error, description, status)

    from ..services.oauth_grants import grant_authorization_code, grant_refresh_token

    try:
        if grant_type == "authorization_code":
            code = str(form.get("code") or "")
            redirect_uri = str(form.get("redirect_uri") or "")
            verifier = form.get("code_verifier")
            if not code or not client_id or not redirect_uri or not verifier:
                raise ToolError(
                    "invalid_request",
                    "code, client_id, redirect_uri and code_verifier are required.",
                )
            result = await grant_authorization_code(
                session,
                code=code,
                client_id=client_id,
                redirect_uri=redirect_uri,
                code_verifier=str(verifier),
                settings=settings,
            )
        elif grant_type == "refresh_token":
            raw = str(form.get("refresh_token") or "")
            if not raw or not client_id:
                raise ToolError("invalid_request", "refresh_token and client_id are required.")
            result = await grant_refresh_token(
                session, refresh_token=raw, client_id=client_id, settings=settings
            )
        else:
            raise ToolError("unsupported_grant_type", "Unsupported grant_type.")
    except ToolError as error:
        if error.code == "INVALID_CLIENT":
            return await fail("invalid_client", error.message, 401)
        if error.code in ("invalid_request", "unsupported_grant_type"):
            return await fail(error.code, error.message)
        return await fail("invalid_grant", error.message)

    await reset_rate_limit(session, keys)
    await session.commit()
    response = Response(content=json.dumps(result), media_type="application/json")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response

