from __future__ import annotations

import time
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..approval import (
    PENDING_APPROVAL_REASON,
    is_admin_role,
    user_state,
)
from ..config import get_settings
from ..db import get_session
from ..deps import (
    admin_notice,
    audit_detail,
    console_nav,
    initials,
    optional_user,
    page_href,
)
from ..errors import ApiAuthError
from ..http import json_error
from ..i18n import t
from ..models import (
    AdminAudit,
    Exercise,
    OauthClient,
    OauthClientResource,
    OauthResource,
    SetEntry,
    User,
    UserApproval,
    Workout,
    WorkoutExercise,
)
from ..security import (
    client_ip,
    constant_time_equal,
    csrf_token,
    csrf_valid,
    current_path,
    request_locale,
    same_origin,
    set_csrf_cookie,
)
from ..services.accounts import (
    approve_user,
    count_active_admins,
    create_user,
    get_user,
    public_user,
    reject_user,
    revoke_user_access,
)
from ..services.admin_audit import record_admin_audit
from ..services.catalog_seed import seed_dataset
from ..services.oauth import (
    ensure_resources,
    is_allowed_redirect_uri,
    is_public_https_url,
)
from ..services.rate_limit import (
    check_rate_limit,
    ip_rate_limit_key,
    record_rate_limit_hit,
    reset_rate_limit,
)
from ..services.user_data import delete_user_data
from ..templating import redirect, render_page

router = APIRouter()
PAGE_SIZE = 50
MAX_SCAN = 1000


def _admin_denied_response(request: Request, locale: str):
    return render_page(
        request,
        "message.html",
        {
            "page_title": t(locale, "admin.noAccessTitle"),
            "message": t(locale, "admin.noAccessMessage"),
            "noindex": True,
        },
        status_code=403,
        locale=locale,
        noindex=True,
    )


async def _admin_page_user(request: Request, session: AsyncSession, locale: str):
    found = await optional_user(session, request)
    if found is None:
        await session.commit()
        next_path = current_path(request) if request.method == "GET" else "/admin/panel"
        return None, redirect(
            f"/sign-in?next={quote(next_path, safe='')}&lang={locale}"
        )
    if not is_admin_role(found.user.role):
        await session.commit()
        return None, _admin_denied_response(request, locale)
    return found, None


async def _admin_json_user(request: Request, session: AsyncSession):
    if not same_origin(request):
        raise ApiAuthError(403, "Cross-origin requests are not allowed.")
    found = await optional_user(session, request)
    if found is None:
        raise ApiAuthError(401, "A session is required.")
    if not is_admin_role(found.user.role):
        raise ApiAuthError(403, "The admin role is required.")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        token = request.headers.get("x-csrf-token") or ""
        if not csrf_valid(request, token):
            raise ApiAuthError(403, "A valid CSRF token is required.")
    return found


def _user_view(
    row: User,
    approval: str | None,
    requested_at: int | None = None,
    reviewed_at: int | None = None,
) -> dict:
    state = user_state(
        role=row.role,
        banned=row.banned,
        ban_reason=row.ban_reason,
        approval_status=approval,
    )
    return {
        "id": row.id,
        "email": row.email,
        "name": row.name,
        "role": row.role,
        "banned": row.banned,
        "ban_reason": row.ban_reason,
        "created_at": row.created_at,
        "state": state,
        "approval_status": approval,
        "requested_at": requested_at,
        "reviewed_at": reviewed_at,
        "initials": initials(row.name, row.email),
    }


async def _user_rows(session: AsyncSession, where=None, limit: int | None = None):
    statement = (
        select(
            User,
            UserApproval.status,
            UserApproval.requested_at,
            UserApproval.reviewed_at,
        )
        .outerjoin(UserApproval, UserApproval.user_id == User.id)
        .order_by(User.created_at.desc())
    )
    if where is not None:
        statement = statement.where(where)
    if limit:
        statement = statement.limit(limit)
    return [
        _user_view(row[0], row[1], row[2], row[3])
        for row in (await session.execute(statement)).all()
    ]


def _pending_condition():
    return or_(
        UserApproval.status == "pending",
        and_(
            UserApproval.user_id.is_(None),
            User.banned.is_(True),
            User.ban_reason == PENDING_APPROVAL_REASON,
        ),
    )


async def _audit_rows(session: AsyncSession, where=None, limit: int = 200):
    statement = (
        select(AdminAudit, User.email)
        .outerjoin(User, AdminAudit.actor_user_id == User.id)
        .order_by(AdminAudit.created_at.desc())
        .limit(limit)
    )
    if where is not None:
        statement = statement.where(where)
    return [
        {
            "id": row[0].id,
            "actor_email": row[1],
            "action": row[0].action,
            "target_type": row[0].target_type,
            "target_id": row[0].target_id,
            "created_at": row[0].created_at,
            "detail": audit_detail(row[0].detail_json),
        }
        for row in (await session.execute(statement)).all()
    ]


def _page_number(value: str | None) -> int:
    try:
        number = int(value or "1")
    except ValueError:
        return 1
    return max(1, number)


def _page_slice(rows: list, page: int) -> dict:
    total = len(rows)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    current = min(page, pages)
    return {
        "items": rows[(current - 1) * PAGE_SIZE : current * PAGE_SIZE],
        "total": total,
        "pages": pages,
        "page": current,
    }


def _admin_context(request: Request, locale: str, admin: User, notice: str | None, **extra):
    settings = get_settings()
    text, tone = admin_notice(locale, notice)
    return {
        "email": admin.email,
        "nav": console_nav(
            locale, request.url.path, is_admin=True, home_url=settings.app_home
        ),
        "nav_label": t(locale, "admin.title"),
        "footer": f"Gymlog · {t(locale, 'admin.title')}",
        "page_notice": text,
        "notice_tone": tone,
        **extra,
    }


def _render_admin(
    request: Request,
    session: AsyncSession,
    admin: User,
    locale: str,
    template: str,
    notice: str | None = None,
    status_code: int = 200,
    **extra,
):
    return render_page(
        request,
        template,
        _admin_context(request, locale, admin, notice, **extra),
        status_code=status_code,
        locale=locale,
        noindex=True,
        console=True,
    )


async def _panel_guard(request: Request, session: AsyncSession, locale: str):
    if not same_origin(request):
        return None, None, render_page(
            request,
            "message.html",
            {
                "page_title": t(locale, "security.forbiddenTitle"),
                "message": t(locale, "security.forbiddenMessage"),
                "noindex": True,
            },
            status_code=403,
            locale=locale,
            noindex=True,
        )
    form = await request.form()
    if not csrf_valid(request, str(form.get("csrf") or "")):
        return None, None, render_page(
            request,
            "message.html",
            {
                "page_title": t(locale, "security.forbiddenTitle"),
                "message": t(locale, "consent.csrfFailed"),
                "noindex": True,
            },
            status_code=400,
            locale=locale,
            noindex=True,
        )
    return form, locale, None


@router.post("/admin/bootstrap")
async def bootstrap(request: Request, session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    ip_key = ip_rate_limit_key("bootstrap", client_ip(request))
    limited = await check_rate_limit(session, [ip_key])
    if limited["blocked"]:
        await session.commit()
        response = json_error(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response
    if not settings.admin_bootstrap_token:
        await session.commit()
        return json_error(500, "NOT_CONFIGURED", "ADMIN_BOOTSTRAP_TOKEN is not set.")
    if not constant_time_equal(
        request.headers.get("x-bootstrap-token") or "", settings.admin_bootstrap_token
    ):
        await record_rate_limit_hit(session, [ip_key])
        await session.commit()
        return json_error(403, "FORBIDDEN", "Invalid bootstrap token.")
    user_count = int(
        (await session.execute(select(func.count()).select_from(User))).scalar_one() or 0
    )
    if user_count > 0:
        await session.commit()
        return json_error(409, "ALREADY_BOOTSTRAPPED", "Users already exist.")
    try:
        payload = await request.json()
    except Exception:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    name = str(payload.get("name") or "").strip()
    if not email or "@" not in email or len(password) < 8 or len(password) > 200 or not name:
        return json_error(400, "INVALID_INPUT", "Provide email, password (8-200) and name.")
    user = await create_user(
        session,
        email=email,
        password=password,
        name=name,
        role="admin",
        approved=True,
        reviewer_id=None,
    )
    await record_admin_audit(
        session,
        action="admin.bootstrap",
        target_type="system",
        target_id=user.id,
        detail={"email": email},
        ip_address=client_ip(request),
    )
    await reset_rate_limit(session, [ip_key])
    await session.commit()
    return Response(
        content=__import__("json").dumps(
            {"ok": True, "user": public_user(user, "approved")}
        ),
        status_code=201,
        media_type="application/json",
    )


@router.get("/admin")
async def admin_root(request: Request):
    lang = request.query_params.get("lang")
    suffix = f"?lang={lang}" if lang in ("en", "ru") else ""
    return redirect(f"/admin/panel{suffix}")


@router.get("/admin/csrf")
async def admin_csrf(request: Request, session: AsyncSession = Depends(get_session)):
    await _admin_json_user(request, session)
    token = csrf_token()
    await session.commit()
    response = Response(
        content=__import__("json").dumps({"ok": True, "token": token}),
        media_type="application/json",
    )
    set_csrf_cookie(response, token)
    return response


@router.get("/admin/users")
async def admin_users_json(request: Request, session: AsyncSession = Depends(get_session)):
    await _admin_json_user(request, session)
    rows = await _user_rows(session)
    await session.commit()
    return {
        "ok": True,
        "items": [
            {
                "id": row["id"],
                "email": row["email"],
                "name": row["name"],
                "role": row["role"] or "user",
                "banned": bool(row["banned"]),
                "banReason": row["ban_reason"],
                "approvalStatus": row.get("approval_status") or row["state"],
                "createdAt": int(row["created_at"].timestamp() * 1000)
                if row["created_at"]
                else None,
            }
            for row in rows
        ],
    }


@router.post("/admin/users")
async def admin_create_user(request: Request, session: AsyncSession = Depends(get_session)):
    guard = await _admin_json_user(request, session)
    try:
        payload = await request.json()
    except Exception:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    name = str(payload.get("name") or "").strip()
    role = str(payload.get("role") or "user")
    if role not in ("admin", "user") or not email or not name or not (8 <= len(password) <= 200):
        return json_error(400, "INVALID_INPUT", "Invalid user fields.")
    try:
        user = await create_user(
            session,
            email=email,
            password=password,
            name=name,
            role=role,
            approved=True,
            reviewer_id=guard.user.id,
        )
    except ValueError:
        return json_error(400, "INVALID_INPUT", "A user with this email already exists.")
    await record_admin_audit(
        session,
        actor_user_id=guard.user.id,
        action="user.create",
        target_type="user",
        target_id=user.id,
        detail={"role": role},
        ip_address=client_ip(request),
    )
    await session.commit()
    return Response(
        content=__import__("json").dumps({"ok": True, "user": public_user(user, "approved")}),
        status_code=201,
        media_type="application/json",
    )


@router.patch("/admin/users/{user_id}")
async def admin_update_user(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    guard = await _admin_json_user(request, session)
    try:
        payload = await request.json()
    except Exception:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    role = payload.get("role")
    banned = payload.get("banned")
    ban_reason = payload.get("banReason")
    if role is not None and role not in ("admin", "user"):
        return json_error(400, "INVALID_INPUT", "role must be admin or user.")
    if banned is not None and not isinstance(banned, bool):
        return json_error(400, "INVALID_INPUT", "banned must be a boolean.")
    target = await get_user(session, user_id)
    if target is None:
        return json_error(404, "NOT_FOUND", "User not found.")
    approval = (
        await session.execute(
            select(UserApproval.status).where(UserApproval.user_id == user_id).limit(1)
        )
    ).scalar_one_or_none()
    active_admins = await count_active_admins(session)
    if role == "user" and is_admin_role(target.role):
        if user_id == guard.user.id:
            return json_error(400, "FORBIDDEN", "You cannot remove your own admin role.")
        if active_admins <= 1:
            return json_error(400, "FORBIDDEN", "The last active administrator is protected.")
    if banned is True:
        if user_id == guard.user.id:
            return json_error(400, "FORBIDDEN", "You cannot ban your own account.")
        if is_admin_role(target.role) and active_admins <= 1:
            return json_error(400, "FORBIDDEN", "The last active administrator is protected.")
    if banned is False and approval in ("pending", "rejected"):
        return json_error(
            409,
            "INVALID_INPUT",
            "A pending registration must be approved through the admin panel.",
        )
    if role is not None:
        target.role = role
        target.updated_at = datetime.now(UTC)
    if banned is True:
        target.banned = True
        target.ban_reason = str(ban_reason)[:500] if ban_reason else "Banned by administrator."
        target.ban_expires = None
        target.updated_at = datetime.now(UTC)
        await revoke_user_access(session, user_id)
    elif banned is False:
        target.banned = False
        target.ban_reason = None
        target.ban_expires = None
        target.updated_at = datetime.now(UTC)
    await record_admin_audit(
        session,
        actor_user_id=guard.user.id,
        action="user.role" if role else ("user.ban" if banned is True else ("user.unban" if banned is False else "user.update")),
        target_type="user",
        target_id=user_id,
        detail={**({"role": role} if role else {}), **({"banned": banned} if banned is not None else {})},
        ip_address=client_ip(request),
    )
    await session.commit()
    refreshed = await _user_rows(session, User.id == user_id)
    return {"ok": True, "user": refreshed[0] if refreshed else public_user(target, approval)}


@router.post("/admin/seed-exercises")
async def admin_seed_exercises(request: Request, session: AsyncSession = Depends(get_session)):
    guard = await _admin_json_user(request, session)
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    exercises = payload.get("exercises")
    dataset = None
    if exercises is not None:
        dataset = exercises
    elif payload.get("url"):
        url = str(payload["url"])
        if not is_public_https_url(url):
            return json_error(400, "INVALID_INPUT", "Expected a public https URL without credentials or a fragment.")
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                response = await client.get(url)
        except httpx.HTTPError:
            return json_error(502, "FETCH_FAILED", "Could not fetch the catalog.")
        if 300 <= response.status_code < 400:
            return json_error(502, "FETCH_FAILED", "Redirects are not allowed during import.")
        if response.status_code != 200:
            return json_error(502, "FETCH_FAILED", f"HTTP {response.status_code}")
        try:
            dataset = response.json()
        except ValueError:
            return json_error(400, "INVALID_INPUT", "Invalid catalog.")
    if not isinstance(dataset, list) or not dataset or len(dataset) > 5000:
        return json_error(
            400,
            "INVALID_INPUT",
            "Pass exercises or url. Use the seed script for the full catalog.",
        )
    stats = await seed_dataset(session, dataset)  # type: ignore[arg-type]
    await record_admin_audit(
        session,
        actor_user_id=guard.user.id,
        action="catalog.seed",
        target_type="system",
        detail=stats,
        ip_address=client_ip(request),
    )
    await session.commit()
    return {"ok": True, **stats}


@router.get("/admin/oauth-clients")
async def admin_oauth_clients(request: Request, session: AsyncSession = Depends(get_session)):
    await _admin_json_user(request, session)
    rows = (
        await session.execute(select(OauthClient).order_by(OauthClient.created_at))
    ).scalars().all()
    await session.commit()
    return {
        "ok": True,
        "items": [
            {
                "clientId": row.client_id,
                "name": row.name,
                "redirectUris": row.redirect_uris,
                "scopes": row.scopes,
                "disabled": bool(row.disabled),
                "createdAt": int(row.created_at.timestamp() * 1000) if row.created_at else None,
            }
            for row in rows
        ],
    }


@router.post("/admin/oauth-clients")
async def admin_upsert_oauth_client(request: Request, session: AsyncSession = Depends(get_session)):
    guard = await _admin_json_user(request, session)
    try:
        payload = await request.json()
    except Exception:
        return json_error(400, "INVALID_INPUT", "Invalid JSON.")
    client_id = str(payload.get("clientId") or "").strip()
    name = str(payload.get("name") or "").strip()
    redirect_uris = payload.get("redirectUris")
    scopes = payload.get("scopes")
    if not client_id or len(client_id) < 3 or not name or not isinstance(redirect_uris, list):
        return json_error(400, "INVALID_INPUT", "clientId, name and redirectUris are required.")
    if not redirect_uris or len(redirect_uris) > 20 or not all(
        isinstance(uri, str) and is_allowed_redirect_uri(uri) for uri in redirect_uris
    ):
        return json_error(400, "INVALID_INPUT", "Expected https:// or loopback http:// without credentials or a fragment")
    if scopes is not None and (
        not isinstance(scopes, list) or not all(isinstance(scope, str) for scope in scopes)
    ):
        return json_error(400, "INVALID_INPUT", "scopes must be a string array.")
    await ensure_resources(session, get_settings())
    client = (
        await session.execute(
            select(OauthClient).where(OauthClient.client_id == client_id).limit(1)
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    all_scopes = scopes or ["openid", "profile", "email", "offline_access", "gymlog:read", "gymlog:write"]
    if client is None:
        session.add(
            OauthClient(
                id=str(__import__("uuid").uuid4()),
                client_id=client_id,
                client_secret=None,
                name=name,
                redirect_uris=redirect_uris,
                scopes=all_scopes,
                token_endpoint_auth_method="none",
                application_type="web",
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                require_pkce=True,
                disabled=False,
                skip_consent=False,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        client.name = name
        client.redirect_uris = redirect_uris
        client.scopes = all_scopes
        client.updated_at = now
    await session.flush()
    settings = get_settings()
    for identifier, resource_name in (
        (settings.mcp_resource, "Gymlog MCP"),
        (settings.api_resource, "Gymlog sync API"),
    ):
        resource = (
            await session.execute(
                select(OauthResource).where(OauthResource.identifier == identifier).limit(1)
            )
        ).scalar_one_or_none()
        if resource is None:
            resource = OauthResource(
                id=str(__import__("uuid").uuid4()),
                identifier=identifier,
                name=resource_name,
                access_token_ttl=3600,
                refresh_token_ttl=30 * 24 * 3600,
                allowed_scopes=["gymlog:read", "gymlog:write"],
                disabled=False,
                policy_version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(resource)
        link = (
            await session.execute(
                select(OauthClientResource).where(
                    OauthClientResource.client_id == client_id,
                    OauthClientResource.resource_id == identifier,
                ).limit(1)
            )
        ).scalar_one_or_none()
        if link is None:
            session.add(
                OauthClientResource(
                    id=str(__import__("uuid").uuid4()),
                    client_id=client_id,
                    resource_id=identifier,
                    created_at=now,
                )
            )
    await record_admin_audit(
        session,
        actor_user_id=guard.user.id,
        action="oauth-client.upsert",
        target_type="oauth-client",
        target_id=client_id,
        detail={"redirectUris": redirect_uris, "scopes": all_scopes},
        ip_address=client_ip(request),
    )
    await session.commit()
    return {
        "ok": True,
        "client": {"clientId": client_id, "name": name, "redirectUris": redirect_uris, "scopes": all_scopes},
    }


# ------------------------------------------------------------------ admin panel


@router.get("/admin/panel")
async def admin_dashboard(request: Request, session: AsyncSession = Depends(get_session)):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    # One statement for all counters: every extra query is another round trip
    # to the database, and the dashboard is the slowest admin page.
    counts = (
        await session.execute(
            select(
                select(func.count()).select_from(User).scalar_subquery(),
                select(func.count())
                .select_from(User)
                .outerjoin(UserApproval, UserApproval.user_id == User.id)
                .where(_pending_condition())
                .scalar_subquery(),
                select(func.count())
                .select_from(User)
                .where(User.banned.is_(False))
                .scalar_subquery(),
                select(func.count())
                .select_from(User)
                .outerjoin(UserApproval, UserApproval.user_id == User.id)
                .where(
                    User.banned.is_(True),
                    or_(UserApproval.status.is_(None), UserApproval.status == "approved"),
                    User.ban_reason != PENDING_APPROVAL_REASON,
                )
                .scalar_subquery(),
                select(func.count())
                .select_from(User)
                .where(User.role.like("%admin%"), User.banned.is_(False))
                .scalar_subquery(),
                select(func.count()).select_from(Workout).scalar_subquery(),
                select(func.count())
                .select_from(Workout)
                .where(Workout.deleted_at.is_not(None))
                .scalar_subquery(),
            )
        )
    ).one()
    (
        users_count,
        pending_count,
        active_count,
        banned_count,
        admins_count,
        workouts_count,
        deleted_count,
    ) = (int(value or 0) for value in counts)
    pending = await _user_rows(session, _pending_condition(), 10)
    audit = await _audit_rows(session, limit=10)
    stats = [
        {"label": t(locale, "admin.dashboard.users"), "value": users_count},
        {"label": t(locale, "admin.dashboard.pending"), "value": pending_count, "tone": "warn"},
        {"label": t(locale, "admin.dashboard.active"), "value": active_count, "tone": "brand"},
        {"label": t(locale, "admin.dashboard.admins"), "value": admins_count},
        {"label": t(locale, "admin.dashboard.banned"), "value": banned_count, "tone": "danger"},
        {"label": t(locale, "admin.dashboard.workouts"), "value": workouts_count},
        {"label": t(locale, "admin.dashboard.deletedWorkouts"), "value": deleted_count, "tone": "danger"},
    ]
    await session.commit()
    return _render_admin(
        request,
        session,
        admin.user,
        locale,
        "admin_dashboard.html",
        notice=request.query_params.get("notice"),
        stats=stats,
        pending=pending,
        audit=audit,
    )


@router.get("/admin/panel/users")
async def admin_users_panel(request: Request, session: AsyncSession = Depends(get_session)):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    q = (request.query_params.get("q") or "").strip()[:120]
    status = request.query_params.get("status") or ""
    where = None
    if q:
        where = or_(User.email.ilike(f"%{q}%"), User.name.ilike(f"%{q}%"))
    active_admins_sq = (
        select(func.count())
        .select_from(User)
        .where(User.role.like("%admin%"), User.banned.is_(False))
        .scalar_subquery()
    )
    statement = (
        select(
            User,
            UserApproval.status,
            UserApproval.requested_at,
            UserApproval.reviewed_at,
            active_admins_sq,
        )
        .outerjoin(UserApproval, UserApproval.user_id == User.id)
        .order_by(User.created_at.desc())
        .limit(MAX_SCAN)
    )
    if where is not None:
        statement = statement.where(where)
    result = (await session.execute(statement)).all()
    rows = [_user_view(row[0], row[1], row[2], row[3]) for row in result]
    if status:
        rows = [row for row in rows if row["state"] == status]
    paged = _page_slice(rows, _page_number(request.query_params.get("page")))
    active_admins = int(result[0][4]) if result else await count_active_admins(session)
    for row in paged["items"]:
        is_self = row["id"] == admin.user.id
        last_admin = row["state"] == "admin" and active_admins <= 1
        row.update(
            {
                "is_self": is_self,
                "last_admin": last_admin,
                "can_approve": row["state"] in ("pending", "rejected"),
                "can_reject": row["state"] == "pending",
                "can_unban": row["state"] == "banned",
                "can_manage": row["state"] in ("approved", "admin") and not is_self and not last_admin,
                "show_delete": not is_self and not last_admin,
            }
        )
    await session.commit()
    return _render_admin(
        request,
        session,
        admin.user,
        locale,
        "admin_users.html",
        notice=request.query_params.get("notice"),
        users=paged["items"],
        q=q,
        status=status,
        page=paged["page"],
        pages=paged["pages"],
        total=paged["total"],
        page_href=lambda page: page_href(
            "/admin/panel/users", {"q": q, "status": status, "lang": locale}, page
        ),
    )


async def _action_target(
    request: Request, session: AsyncSession, locale: str, user_id: str
):
    form, _locale, error = await _panel_guard(request, session, locale)
    if error:
        return None, None, error
    target = await get_user(session, user_id)
    if target is None:
        return None, None, redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    return form, target, None


@router.post("/admin/panel/users/{user_id}/approve")
async def panel_approve(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    form, target, error = await _action_target(request, session, locale, user_id)
    if error:
        return error
    try:
        await approve_user(session, user_id, admin.user.id)
        await record_admin_audit(
            session,
            actor_user_id=admin.user.id,
            action="user.approve",
            target_type="user",
            target_id=user_id,
            ip_address=client_ip(request),
        )
        await session.commit()
    except Exception:
        await session.rollback()
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    return redirect(f"/admin/panel/users?notice=approved&lang={locale}")


@router.post("/admin/panel/users/{user_id}/reject")
async def panel_reject(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    if user_id == admin.user.id:
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    form, target, error = await _action_target(request, session, locale, user_id)
    if error:
        return error
    try:
        await reject_user(session, user_id, admin.user.id)
        await record_admin_audit(
            session,
            actor_user_id=admin.user.id,
            action="user.reject",
            target_type="user",
            target_id=user_id,
            ip_address=client_ip(request),
        )
        await session.commit()
    except Exception:
        await session.rollback()
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    return redirect(f"/admin/panel/users?notice=rejected&lang={locale}")


@router.post("/admin/panel/users/{user_id}/ban")
async def panel_ban(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    if user_id == admin.user.id:
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    form, target, error = await _action_target(request, session, locale, user_id)
    if error:
        return error
    active_admins = await count_active_admins(session)
    if is_admin_role(target.role) and active_admins <= 1:
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    reason = str(form.get("ban_reason") or "").strip()[:200]
    target.banned = True
    target.ban_reason = reason or "Banned by administrator."
    target.ban_expires = None
    target.updated_at = datetime.now(UTC)
    await revoke_user_access(session, user_id)
    await record_admin_audit(
        session,
        actor_user_id=admin.user.id,
        action="user.ban",
        target_type="user",
        target_id=user_id,
        detail={"reason": reason} if reason else None,
        ip_address=client_ip(request),
    )
    await session.commit()
    return redirect(f"/admin/panel/users?notice=banned&lang={locale}")


@router.post("/admin/panel/users/{user_id}/unban")
async def panel_unban(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    form, target, error = await _action_target(request, session, locale, user_id)
    if error:
        return error
    approval = (
        await session.execute(
            select(UserApproval.status).where(UserApproval.user_id == user_id).limit(1)
        )
    ).scalar_one_or_none()
    if approval in ("pending", "rejected"):
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    target.banned = False
    target.ban_reason = None
    target.ban_expires = None
    target.updated_at = datetime.now(UTC)
    await record_admin_audit(
        session,
        actor_user_id=admin.user.id,
        action="user.unban",
        target_type="user",
        target_id=user_id,
        ip_address=client_ip(request),
    )
    await session.commit()
    return redirect(f"/admin/panel/users?notice=unbanned&lang={locale}")


@router.post("/admin/panel/users/{user_id}/role")
async def panel_role(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    form, target, error = await _action_target(request, session, locale, user_id)
    if error:
        return error
    role = str(form.get("role") or "")
    if role not in ("admin", "user"):
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    if user_id == admin.user.id and role == "user":
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    active_admins = await count_active_admins(session)
    if role == "user" and is_admin_role(target.role) and active_admins <= 1:
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    target.role = role
    target.updated_at = datetime.now(UTC)
    await record_admin_audit(
        session,
        actor_user_id=admin.user.id,
        action="user.role",
        target_type="user",
        target_id=user_id,
        detail={"role": role},
        ip_address=client_ip(request),
    )
    await session.commit()
    return redirect(f"/admin/panel/users?notice=roleUpdated&lang={locale}")


@router.post("/admin/panel/users/{user_id}/delete")
async def panel_delete_user(
    request: Request, user_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    if user_id == admin.user.id:
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    form, target, error = await _action_target(request, session, locale, user_id)
    if error:
        return error
    active_admins = await count_active_admins(session)
    if is_admin_role(target.role) and not target.banned and active_admins <= 1:
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    confirm_email = str(form.get("confirm_email") or form.get("email") or "").strip().lower()
    if not confirm_email or confirm_email != target.email.strip().lower():
        return redirect(f"/admin/panel/users?notice=deleteConfirm&lang={locale}")
    try:
        await delete_user_data(
            session,
            user_id,
            actor_user_id=admin.user.id,
            action="user.delete",
            ip_address=client_ip(request),
        )
        await session.commit()
    except Exception:
        await session.rollback()
        return redirect(f"/admin/panel/users?notice=actionFailed&lang={locale}")
    return redirect(f"/admin/panel/users?notice=userDeleted&lang={locale}")


@router.get("/admin/panel/workouts")
async def admin_workouts_panel(request: Request, session: AsyncSession = Depends(get_session)):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    email = (request.query_params.get("email") or "").strip()[:200]
    date = (request.query_params.get("date") or "").strip()[:20]
    workout_id = (request.query_params.get("id") or "").strip()[:100]
    status = request.query_params.get("status") or ""
    conditions = []
    if email:
        conditions.append(User.email.ilike(f"%{email}%"))
    if date:
        conditions.append(Workout.date == date)
    if workout_id:
        conditions.append(Workout.id == workout_id)
    if status == "deleted":
        conditions.append(Workout.deleted_at.is_not(None))
    if status == "active":
        conditions.append(Workout.deleted_at.is_(None))
    rows = (
        await session.execute(
            select(Workout, User.email, User.name)
            .outerjoin(User, Workout.user_id == User.id)
            .where(and_(*conditions) if conditions else True)
            .order_by(Workout.date.desc(), Workout.created_at.desc())
            .limit(MAX_SCAN)
        )
    ).all()
    views = [
        {
            "id": row[0].id,
            "date": row[0].date,
            "note": row[0].note,
            "source": row[0].source,
            "created_at": row[0].created_at,
            "updated_at": row[0].updated_at,
            "deleted_at": row[0].deleted_at,
            "user_email": row[1] or "—",
            "user_name": row[2] or "—",
            "initials": initials(row[2] or "", row[1] or ""),
        }
        for row in rows
    ]
    paged = _page_slice(views, _page_number(request.query_params.get("page")))
    filters = {"email": email, "date": date, "id": workout_id, "status": status}
    await session.commit()
    return _render_admin(
        request,
        session,
        admin.user,
        locale,
        "admin_workouts.html",
        notice=request.query_params.get("notice"),
        workouts=paged["items"],
        filters=filters,
        page=paged["page"],
        pages=paged["pages"],
        total=paged["total"],
        page_href=lambda page: page_href(
            "/admin/panel/workouts", {**filters, "lang": locale}, page
        ),
    )


@router.get("/admin/panel/workouts/{workout_id}")
async def admin_workout_panel(
    request: Request, workout_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    row = (
        await session.execute(
            select(Workout, User.email, User.name)
            .outerjoin(User, Workout.user_id == User.id)
            .where(Workout.id == workout_id)
            .limit(1)
        )
    ).first()
    if row is None:
        await session.commit()
        return render_page(
            request,
            "message.html",
            {
                "page_title": t(locale, "admin.workout.heading"),
                "message": t(locale, "admin.workouts.empty"),
                "noindex": True,
            },
            status_code=404,
            locale=locale,
            noindex=True,
        )
    entries = (
        await session.execute(
            select(WorkoutExercise, Exercise.name_en, Exercise.name_ru)
            .join(Exercise, WorkoutExercise.exercise_id == Exercise.id)
            .where(WorkoutExercise.workout_id == workout_id)
            .order_by(WorkoutExercise.position)
        )
    ).all()
    all_sets = (
        await session.execute(
            select(SetEntry)
            .where(SetEntry.workout_id == workout_id)
            .order_by(SetEntry.exercise_id, SetEntry.position)
        )
    ).scalars().all()
    sets_by_exercise: dict[str, list] = {}
    for item in all_sets:
        sets_by_exercise.setdefault(item.exercise_id, []).append(item)
    exercises = [
        {
            "entry_id": item[0].id,
            "exercise_id": item[0].exercise_id,
            "name": item[1],
            "name_ru": item[2],
            "position": item[0].position,
            "sets": [
                {
                    "id": set_item.id,
                    "position": set_item.position,
                    "weight": set_item.weight_kg,
                    "reps": set_item.reps,
                    "deleted_at": set_item.deleted_at,
                }
                for set_item in sets_by_exercise.get(item[0].exercise_id, [])
            ],
        }
        for item in entries
    ]
    audit = await _audit_rows(
        session,
        and_(AdminAudit.target_type == "workout", AdminAudit.target_id == workout_id),
    )
    workout = {
        "id": row[0].id,
        "date": row[0].date,
        "note": row[0].note,
        "source": row[0].source,
        "created_at": row[0].created_at,
        "updated_at": row[0].updated_at,
        "deleted_at": row[0].deleted_at,
        "user_email": row[1] or "—",
        "user_name": row[2] or "—",
    }
    await session.commit()
    return _render_admin(
        request,
        session,
        admin.user,
        locale,
        "admin_workout.html",
        notice=request.query_params.get("notice"),
        workout=workout,
        exercises=exercises,
        audit=audit,
    )


async def _change_workout_deleted(
    request: Request,
    session: AsyncSession,
    locale: str,
    workout_id: str,
    *,
    restore: bool,
):
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    form, _locale, error = await _panel_guard(request, session, locale)
    if error:
        return error
    workout = (
        await session.execute(select(Workout).where(Workout.id == workout_id).limit(1))
    ).scalar_one_or_none()
    if workout is None:
        return redirect(f"/admin/panel/workouts?notice=actionFailed&lang={locale}")
    now = int(time.time() * 1000)
    workout.deleted_at = None if restore else now
    workout.updated_at = now
    await record_admin_audit(
        session,
        actor_user_id=admin.user.id,
        action="workout.restore" if restore else "workout.delete",
        target_type="workout",
        target_id=workout_id,
        detail={"date": workout.date, "userId": workout.user_id},
        ip_address=client_ip(request),
    )
    await session.commit()
    return redirect(
        f"/admin/panel/workouts/{workout_id}?notice={'workoutRestored' if restore else 'workoutDeleted'}&lang={locale}"
    )


@router.post("/admin/panel/workouts/{workout_id}/delete")
async def panel_workout_delete(
    request: Request, workout_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    return await _change_workout_deleted(
        request, session, locale, workout_id, restore=False
    )


@router.post("/admin/panel/workouts/{workout_id}/restore")
async def panel_workout_restore(
    request: Request, workout_id: str, session: AsyncSession = Depends(get_session)
):
    locale = request_locale(request)
    return await _change_workout_deleted(
        request, session, locale, workout_id, restore=True
    )


@router.get("/admin/panel/audit")
async def admin_audit_panel(request: Request, session: AsyncSession = Depends(get_session)):
    locale = request_locale(request)
    admin, error = await _admin_page_user(request, session, locale)
    if error:
        return error
    rows = await _audit_rows(session)
    await session.commit()
    return _render_admin(
        request,
        session,
        admin.user,
        locale,
        "admin_audit.html",
        rows=rows,
    )
