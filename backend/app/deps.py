from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from .approval import is_admin_role
from .i18n import t
from .models import AuthSession, User
from .services.accounts import get_session_user


@dataclass
class CurrentUser:
    session: AuthSession
    user: User


async def optional_user(session: AsyncSession, request: Request) -> CurrentUser | None:
    found = await get_session_user(session, request.cookies.get("session_token"))
    if found is None:
        return None
    auth_session, user = found
    return CurrentUser(session=auth_session, user=user)


async def require_user(session: AsyncSession, request: Request) -> CurrentUser:
    from .errors import ApiAuthError

    value = await optional_user(session, request)
    if value is None:
        raise ApiAuthError(401, "A session is required.")
    return value


def require_admin(value: CurrentUser) -> CurrentUser:
    from .errors import ApiAuthError

    if not is_admin_role(value.user.role):
        raise ApiAuthError(403, "The admin role is required.")
    return value


def initials(name: str, email: str) -> str:
    words = [word for word in (name or "").strip().split() if word]
    value = "".join(word[0].upper() for word in words[:2])
    return value or (email[:1].upper() if email else "?")


def admin_notice(locale: str, notice: str | None) -> tuple[str | None, str]:
    mapping = {
        "approved": ("admin.notice.approved", "success"),
        "rejected": ("admin.notice.rejected", "success"),
        "banned": ("admin.notice.banned", "success"),
        "unbanned": ("admin.notice.unbanned", "success"),
        "roleUpdated": ("admin.notice.roleUpdated", "success"),
        "workoutDeleted": ("admin.notice.workoutDeleted", "success"),
        "workoutRestored": ("admin.notice.workoutRestored", "success"),
        "userDeleted": ("admin.notice.userDeleted", "success"),
        "deleteConfirm": ("admin.notice.deleteConfirm", "warning"),
        "actionFailed": ("admin.notice.actionFailed", "error"),
    }
    if not notice or notice not in mapping:
        return None, "success"
    key, tone = mapping[notice]
    return t(locale, key), tone


def console_nav(locale: str, current: str, *, is_admin: bool, home_url: str | None) -> list[dict]:
    path = current.split("?")[0]
    if is_admin:
        items = [
            ("/admin/panel", "admin.nav.dashboard", True),
            ("/admin/panel/users", "admin.nav.users", False),
            ("/admin/panel/workouts", "admin.nav.workouts", False),
            ("/admin/panel/audit", "admin.nav.audit", False),
            ("/account", "admin.nav.account", True),
        ]
        return [
            {
                "href": href,
                "label": t(locale, key),
                "current": path == href if exact else (path == href or path.startswith(href + "/")),
            }
            for href, key, exact in items
        ]
    items = [("/account", "account.nav.account", True)]
    if home_url:
        items.append((home_url, "common.openApp", True))
    return [
        {
            "href": href,
            "label": t(locale, key),
            "current": not href.startswith("http") and path == href,
        }
        for href, key, exact in items
    ]


def audit_detail(value: str | None) -> str | None:
    if not value:
        return None
    import json

    try:
        parsed = json.loads(value)
    except ValueError:
        return value[:180]
    if not isinstance(parsed, dict):
        return value[:180]
    return " · ".join(f"{key}={value}" for key, value in parsed.items())[:180]


def page_href(path: str, params: dict[str, str], page: int) -> str:
    from urllib.parse import urlencode

    values = {key: value for key, value in params.items() if value}
    values["page"] = str(page)
    return f"{path}?{urlencode(values)}"
