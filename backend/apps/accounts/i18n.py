"""i18n helpers ported from the Go web package."""

from __future__ import annotations

import re

from .i18n_data import CATALOG
from .security import LOCALE_COOKIE

_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def normalize_locale(value: str | None) -> str:
    if not value:
        return ""
    base = str(value).strip().lower()
    for sep in ("-", "_"):
        if sep in base:
            base = base.split(sep, 1)[0]
            break
    if base in ("en", "ru"):
        return base
    return ""


def _accept_language_entries(header: str) -> list[tuple[float, int, str]]:
    entries: list[tuple[float, int, str]] = []
    if not header:
        return entries
    for index, part in enumerate(header.split(",")):
        pieces = part.strip().split(";")
        tag = pieces[0].strip() if pieces else ""
        quality = 1.0
        for param in pieces[1:]:
            param = param.strip()
            name, sep, raw = param.partition("=")
            if sep and name.strip().lower() == "q":
                try:
                    quality = float(raw.strip())
                except ValueError:
                    quality = 0.0
        if tag and quality > 0:
            entries.append((quality, index, tag))
    entries.sort(key=lambda item: (-item[0], item[1]))
    return entries


def detect_locale(header: str | None) -> str:
    if not header:
        return "en"
    for _quality, _index, tag in _accept_language_entries(header):
        loc = normalize_locale(tag)
        if loc:
            return loc
    return "en"


def resolve_locale(explicit: str | None, cookie: str | None, accept_language: str | None) -> str:
    loc = normalize_locale(explicit)
    if loc:
        return loc
    loc = normalize_locale(cookie)
    if loc:
        return loc
    return detect_locale(accept_language)


def request_locale(request, explicit: str | None = "") -> str:
    if not explicit:
        explicit = request.GET.get("lang") or ""
    cookie_value = request.COOKIES.get(LOCALE_COOKIE, "")
    return resolve_locale(
        explicit,
        cookie_value,
        request.headers.get("Accept-Language", ""),
    )


def translate(locale: str, key: str, params: dict | None = None) -> str:
    dic = CATALOG.get(locale) or CATALOG.get("en") or {}
    template = dic.get(key, "")
    if not template:
        template = CATALOG.get("en", {}).get(key, "")
    if not template:
        template = key
    if not params:
        return template

    def replace(match):
        name = match.group(1)
        if name in params:
            return str(params[name])
        return match.group(0)

    return _PLACEHOLDER_RE.sub(replace, template)


def T(locale: str, key: str, params: dict | None = None) -> str:
    return translate(locale, key, params)


def scope_label(locale: str, scope: str) -> str:
    key = "scope." + scope
    if key in CATALOG.get("en", {}):
        return translate(locale, key)
    return scope


ADMIN_NOTICES = {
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


def admin_notice(locale: str, notice: str) -> tuple[str, str]:
    item = ADMIN_NOTICES.get(notice)
    if item:
        return translate(locale, item[0]), item[1]
    return "", "success"


_MONTHS_EN = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_MONTHS_RU = ["", "янв.", "февр.", "мар.", "апр.", "мая", "июн.", "июл.", "авг.", "сент.", "окт.", "нояб.", "дек."]


def format_medium_date(locale: str, value) -> str:
    if not value:
        return "—"
    if locale == "ru":
        return f"{value.day} {_MONTHS_RU[value.month]} {value.year} г."
    return f"{_MONTHS_EN[value.month]} {value.day}, {value.year}"


def format_medium_datetime(locale: str, value) -> str:
    if not value:
        return "—"
    if locale == "ru":
        return (
            f"{value.day} {_MONTHS_RU[value.month]} {value.year} г., "
            f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
        )
    hour = value.hour
    ampm = "AM"
    if hour >= 12:
        ampm = "PM"
    hour12 = hour % 12 or 12
    return (
        f"{_MONTHS_EN[value.month]} {value.day}, {value.year}, "
        f"{hour12}:{value.minute:02d}:{value.second:02d} {ampm}"
    )
