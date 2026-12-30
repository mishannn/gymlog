from datetime import datetime, timezone as dt_timezone

from django import template

from apps.accounts import i18n, services
from apps.accounts.security import locale_href as _locale_href
from apps.accounts.security import switch_locale_href as _switch_locale_href

register = template.Library()


@register.simple_tag
def t(locale, key, **params):
    return i18n.translate(locale, key, params or None)


@register.simple_tag
def locale_href(path, locale):
    return _locale_href(path, locale)


@register.simple_tag
def switch_locale_href(locale, current):
    return _switch_locale_href(locale, current)


def _as_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        if not value:
            return None
        if value > 10_000_000_000:
            value = value / 1000.0
        return datetime.fromtimestamp(value, tz=dt_timezone.utc)
    return None


@register.simple_tag
def format_date(locale, value):
    dt = _as_datetime(value)
    if dt is None:
        return "—"
    return i18n.format_medium_date(locale, dt)


@register.simple_tag
def format_when(locale, value):
    dt = _as_datetime(value)
    if dt is None:
        return "—"
    return i18n.format_medium_datetime(locale, dt)


@register.simple_tag
def initials(name, email):
    return services.initials(name, email)
