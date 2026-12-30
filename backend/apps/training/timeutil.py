"""Date/time helpers matching internal/timeutil semantics (timezone-aware)."""

from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

_DATE_KEY_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_TIME_KEY_RE = re.compile(r"^[0-9]{2}:[0-9]{2}$")
_DEFAULT_TZ = "Europe/Moscow"


def is_date_key(value) -> bool:
    if not isinstance(value, str) or not _DATE_KEY_RE.match(value):
        return False
    try:
        dt.datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def is_time_key(value) -> bool:
    if not isinstance(value, str) or not _TIME_KEY_RE.match(value):
        return False
    hour = int(value[0:2])
    minute = int(value[3:5])
    return 0 <= hour <= 23 and 0 <= minute <= 59


def _zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except Exception:
        try:
            return ZoneInfo(_DEFAULT_TZ)
        except Exception:
            return ZoneInfo("UTC")


def valid_timezone(value: str) -> bool:
    if not isinstance(value, str) or value == "":
        return False
    try:
        ZoneInfo(value)
    except Exception:
        return False
    return True


def date_key_in_timezone(tz: str, timestamp_ms: int | None = None) -> str:
    if timestamp_ms is None:
        instant = dt.datetime.now(dt.timezone.utc)
    else:
        instant = dt.datetime.fromtimestamp(timestamp_ms / 1000.0, tz=dt.timezone.utc)
    return instant.astimezone(_zone(tz)).strftime("%Y-%m-%d")


def today_key(tz: str) -> str:
    return date_key_in_timezone(tz, None)


def shift_date_key(date_key: str, days: int) -> str:
    try:
        value = dt.datetime.strptime(date_key, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return date_key
    return (value + dt.timedelta(days=days)).strftime("%Y-%m-%d")


def start_of_week_key(date_key: str) -> str:
    try:
        value = dt.datetime.strptime(date_key, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return date_key
    weekday = value.isoweekday()  # Monday=1 .. Sunday=7
    return (value - dt.timedelta(days=weekday - 1)).strftime("%Y-%m-%d")


def week_range(tz: str, from_key: str, to_key: str) -> dict[str, str]:
    today = today_key(tz)
    start = start_of_week_key(today)
    if from_key and is_date_key(from_key):
        start = from_key
    end = today
    if to_key and is_date_key(to_key):
        end = to_key
    return {"from": start, "to": end, "today": today}
