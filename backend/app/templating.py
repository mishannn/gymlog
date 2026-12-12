from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from babel.dates import format_date as _format_date
from babel.dates import format_datetime as _format_datetime
from babel.numbers import format_decimal
from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .approval import is_admin_role, user_state
from .config import get_settings
from .i18n import scope_label, t
from .security import (
    csrf_token,
    current_path,
    request_locale,
    set_csrf_cookie,
    set_locale_cookie,
)

TEMPLATE_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

LOCALE_TAG = {"en": "en_US", "ru": "ru_RU"}


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, UTC)
    return None


def format_when(locale: str, value: Any) -> str:
    date = _as_datetime(value)
    if date is None:
        return "—"
    return _format_datetime(date, format="medium", tzinfo=UTC, locale=LOCALE_TAG[locale])


def format_date(locale: str, value: Any) -> str:
    date = _as_datetime(value)
    if date is None:
        return "—"
    return _format_date(date, format="medium", locale=LOCALE_TAG[locale])


def format_day(locale: str, value: str | None) -> str:
    if not value:
        return "—"
    try:
        date = datetime.fromisoformat(value)
    except ValueError:
        return value
    return _format_date(date, format="medium", locale=LOCALE_TAG[locale])


def format_weight(locale: str, value: float) -> str:
    return format_decimal(value, locale=LOCALE_TAG[locale], decimal_quantization=True, format="##0.##")


def locale_href(path: str, locale: str) -> str:
    from urllib.parse import parse_qsl, urlencode, urlsplit

    parsed = urlsplit(path or "/")
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key != "lang"]
    query.append(("lang", locale))
    return f"{parsed.path or '/'}?{urlencode(query)}"


templates.env.globals.update(
    t=t,
    scope_label=scope_label,
    is_admin_role=is_admin_role,
    user_state=user_state,
    format_when=format_when,
    format_date=format_date,
    format_day=format_day,
    format_weight=format_weight,
    locale_href=locale_href,
    max=max,
    min=min,
)


def app_styles() -> str:
    return (STATIC_DIR / "app.css").read_text()


def console_styles() -> str:
    return (STATIC_DIR / "console.css").read_text()


PAGE_TITLES = {
    "home.html": "Gymlog API",
    "sign_in.html": "Sign in",
    "register.html": "Create account",
    "register_success.html": "Registration submitted",
    "consent.html": "Consent",
    "account.html": "Account",
    "admin_dashboard.html": "Dashboard",
    "admin_users.html": "Users",
    "admin_workouts.html": "Workouts",
    "admin_workout.html": "Workout details",
    "admin_audit.html": "Audit log",
}


def render_page(
    request: Request,
    template: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
    locale: str | None = None,
    noindex: bool = False,
    console: bool = False,
) -> HTMLResponse:
    settings = get_settings()
    locale = locale or request_locale(request)
    token = csrf_token()
    values: dict[str, Any] = {
        "request": request,
        "locale": locale,
        "csrf": token,
        "current_path": current_path(request),
        "home_url": settings.app_home,
        "noindex": noindex,
        "styles": app_styles() + ("\n" + console_styles() if console else ""),
        "title": PAGE_TITLES.get(template, "Gymlog"),
        **(context or {}),
    }
    if template == "message.html":
        values["title"] = values.get("page_title") or "Gymlog"
    html = templates.get_template(template).render(**values)
    response = HTMLResponse(html, status_code=status_code)
    set_csrf_cookie(response, token, settings)
    set_locale_cookie(response, locale, settings)
    if noindex:
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return response


def redirect(url: str, status_code: int = 302) -> RedirectResponse:
    return RedirectResponse(url, status_code=status_code)
