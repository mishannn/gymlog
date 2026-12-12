from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..approval import is_admin_role, user_state
from ..config import get_settings
from ..db import get_session
from ..deps import console_nav, optional_user
from ..i18n import t
from ..models import (
    AuthSession,
    OauthAccessToken,
    OauthConsent,
    OauthRefreshToken,
)
from ..security import (
    clear_session_cookie,
    client_ip,
    constant_time_equal,
    csrf_valid,
    hash_identifier,
    request_locale,
    same_origin,
    set_session_cookie,
)
from ..services.accounts import (
    approval_status,
    count_active_admins,
    create_session,
    get_auth_account,
    verify_password,
)
from ..services.admin_audit import record_admin_audit
from ..services.rate_limit import (
    check_rate_limit,
    ip_rate_limit_key,
    record_rate_limit_hit,
    reset_rate_limit,
    user_rate_limit_key,
)
from ..services.user_data import delete_user_data
from ..templating import redirect, render_page

router = APIRouter()

APPROVAL_KEYS = {
    "pending": "account.approval.pending",
    "approved": "account.approval.approved",
    "rejected": "account.approval.rejected",
    "banned": "account.approval.banned",
    "admin": "account.approval.approved",
}
STATUS_KEYS = {
    "pending": "admin.users.status.pending",
    "approved": "admin.users.status.approved",
    "rejected": "admin.users.status.rejected",
    "banned": "admin.users.status.banned",
    "admin": "admin.users.status.admin",
}


def _status_tone(state: str) -> str:
    return "approved" if state == "admin" else state


def _account_context(
    request: Request, locale: str, profile: dict, active_admins: int, **extra
) -> dict:
    state = profile["state"]
    last_admin = (
        is_admin_role(profile.get("role"))
        and not profile.get("banned")
        and active_admins <= 1
    )
    settings = get_settings()
    return {
        "email": profile["email"],
        "nav": console_nav(
            locale,
            request.url.path,
            is_admin=is_admin_role(profile.get("role")),
            home_url=settings.app_home,
        ),
        "nav_label": t(locale, "account.title"),
        "footer": f"Gymlog · {t(locale, 'account.title')}",
        "profile": profile,
        "last_admin": last_admin,
        "status_label": t(locale, STATUS_KEYS.get(state, "admin.users.status.approved")),
        "status_tone": _status_tone(state),
        "approval_label": t(locale, APPROVAL_KEYS.get(state, "account.approval.approved")),
        "approval_tone": _status_tone(state),
        **extra,
    }


async def _profile(session: AsyncSession, user) -> dict:
    approval = await approval_status(session, user.id)
    state = user_state(
        role=user.role,
        banned=user.banned,
        ban_reason=user.ban_reason,
        approval_status=approval,
    )
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "banned": user.banned,
        "created_at": user.created_at,
        "state": state,
    }


async def _render_account(
    request: Request,
    session: AsyncSession,
    user,
    *,
    locale: str,
    error: str | None = None,
    page_notice: str | None = None,
    status_code: int = 200,
):
    profile = await _profile(session, user)
    active_admins = await count_active_admins(session)
    return render_page(
        request,
        "account.html",
        _account_context(
            request,
            locale,
            profile,
            active_admins,
            error=error,
            page_notice=page_notice,
        ),
        status_code=status_code,
        locale=locale,
        noindex=True,
        console=True,
    )


def _guard_failure(request: Request, locale: str, message: str, status: int = 400):
    return render_page(
        request,
        "message.html",
        {
            "page_title": t(locale, "security.forbiddenTitle"),
            "message": message,
            "noindex": True,
        },
        status_code=status,
        locale=locale,
        noindex=True,
    )


@router.get("/account")
async def account_page(request: Request, session: AsyncSession = Depends(get_session)):
    locale = request_locale(request)
    found = await optional_user(session, request)
    if found is None:
        await session.commit()
        return redirect(f"/sign-in?next=%2Faccount&lang={locale}")
    notice = request.query_params.get("notice")
    page_notice = (
        t(locale, "account.passwordChanged") if notice == "passwordChanged" else None
    )
    await session.commit()
    return await _render_account(
        request, session, found.user, locale=locale, page_notice=page_notice
    )


async def _action_keys(request: Request, user_id: str, scope: str) -> list[str]:
    settings = get_settings()
    return [
        ip_rate_limit_key(scope, client_ip(request)),
        user_rate_limit_key(scope, hash_identifier(settings.better_auth_secret, user_id)),
    ]


@router.post("/account/password")
async def change_password(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    locale = request_locale(request, str(form.get("lang") or "") or None)
    found = await optional_user(session, request)
    if found is None:
        await session.commit()
        return redirect(f"/sign-in?next=%2Faccount&lang={locale}")
    if not same_origin(request):
        return _guard_failure(
            request, locale, t(locale, "security.forbiddenMessage"), 403
        )
    if not csrf_valid(request, str(form.get("csrf") or "")):
        return _guard_failure(request, locale, t(locale, "consent.csrfFailed"), 400)

    current = str(form.get("current_password") or form.get("password") or "")
    new_password = str(form.get("new_password") or "")
    confirmation = str(
        form.get("new_password_confirm") or form.get("confirm_password") or ""
    )
    if not current or not new_password:
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "account.passwordError"),
            status_code=400,
        )
    if len(new_password) < 8:
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "register.passwordTooShort"),
            status_code=400,
        )
    if len(new_password) > 200:
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "register.passwordTooLong"),
            status_code=400,
        )
    if new_password != confirmation:
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "register.passwordMismatch"),
            status_code=400,
        )

    keys = await _action_keys(request, found.user.id, "password")
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        response = await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "security.rateLimited", {"seconds": limited["retry_after"]}),
            status_code=429,
        )
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response

    account = await get_auth_account(session, found.user.id)
    valid, _ = verify_password(current, account.password if account else None)
    if not valid:
        await record_rate_limit_hit(session, keys)
        blocked = await check_rate_limit(session, keys)
        await session.commit()
        if blocked["blocked"]:
            response = await _render_account(
                request,
                session,
                found.user,
                locale=locale,
                error=t(
                    locale, "security.rateLimited", {"seconds": blocked["retry_after"]}
                ),
                status_code=429,
            )
            response.headers["Retry-After"] = str(blocked["retry_after"])
            return response
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "account.passwordError"),
            status_code=400,
        )

    from ..services.accounts import hash_password

    account.password = hash_password(new_password)
    account.updated_at = datetime.now(UTC)
    others = (
        await session.execute(
            select(AuthSession).where(
                AuthSession.user_id == found.user.id, AuthSession.id != found.session.id
            )
        )
    ).scalars().all()
    for item in others:
        await session.delete(item)
    await session.execute(
        delete(OauthAccessToken).where(OauthAccessToken.user_id == found.user.id)
    )
    await session.execute(
        delete(OauthRefreshToken).where(OauthRefreshToken.user_id == found.user.id)
    )
    await session.execute(delete(OauthConsent).where(OauthConsent.user_id == found.user.id))
    await session.delete(found.session)
    token = await create_session(session, found.user, request)
    await record_admin_audit(
        session,
        actor_user_id=found.user.id,
        action="account.password_change",
        target_type="user",
        target_id=found.user.id,
        ip_address=client_ip(request),
    )
    await reset_rate_limit(session, keys)
    await session.commit()
    response = redirect(f"/account?lang={locale}&notice=passwordChanged")
    set_session_cookie(response, token)
    return response


@router.post("/account/delete")
async def delete_account(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    locale = request_locale(request, str(form.get("lang") or "") or None)
    found = await optional_user(session, request)
    if found is None:
        await session.commit()
        return redirect(f"/sign-in?next=%2Faccount&lang={locale}")
    if not same_origin(request):
        return _guard_failure(
            request, locale, t(locale, "security.forbiddenMessage"), 403
        )
    if not csrf_valid(request, str(form.get("csrf") or "")):
        return _guard_failure(request, locale, t(locale, "consent.csrfFailed"), 400)

    keys = await _action_keys(request, found.user.id, "account-delete")
    limited = await check_rate_limit(session, keys)
    if limited["blocked"]:
        response = await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "security.rateLimited", {"seconds": limited["retry_after"]}),
            status_code=429,
        )
        response.headers["Retry-After"] = str(limited["retry_after"])
        return response

    password = str(form.get("current_password") or form.get("password") or "")
    email = str(form.get("confirm_email") or form.get("email") or "").strip().lower()
    account = await get_auth_account(session, found.user.id)
    valid, _ = verify_password(password, account.password if account else None)
    email_valid = bool(email) and constant_time_equal(found.user.email.strip().lower(), email)
    if not valid or not email_valid:
        await record_rate_limit_hit(session, keys)
        blocked = await check_rate_limit(session, keys)
        await session.commit()
        if blocked["blocked"]:
            response = await _render_account(
                request,
                session,
                found.user,
                locale=locale,
                error=t(
                    locale, "security.rateLimited", {"seconds": blocked["retry_after"]}
                ),
                status_code=429,
            )
            response.headers["Retry-After"] = str(blocked["retry_after"])
            return response
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "account.delete.error"),
            status_code=400,
        )

    active_admins = await count_active_admins(session)
    last_admin = (
        is_admin_role(found.user.role) and not found.user.banned and active_admins <= 1
    )
    if last_admin and not form.get("confirm_last_admin"):
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "account.delete.lastAdminRequired"),
            status_code=400,
        )

    try:
        await delete_user_data(
            session,
            found.user.id,
            actor_user_id=found.user.id,
            action="account.delete",
            ip_address=client_ip(request),
        )
        await reset_rate_limit(session, keys)
        await session.commit()
    except Exception:
        await session.rollback()
        return await _render_account(
            request,
            session,
            found.user,
            locale=locale,
            error=t(locale, "account.delete.error"),
            status_code=500,
        )
    response = redirect(f"/sign-in?deleted=1&lang={locale}")
    clear_session_cookie(response)
    return response
