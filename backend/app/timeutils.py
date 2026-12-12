from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DATE_KEY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_date_key(value: object) -> bool:
    if not isinstance(value, str) or not DATE_KEY_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def date_key_in_timezone(time_zone: str, timestamp: float | None = None) -> str:
    instant = datetime.now(UTC) if timestamp is None else datetime.fromtimestamp(timestamp / 1000, UTC)
    try:
        return instant.astimezone(ZoneInfo(time_zone)).strftime("%Y-%m-%d")
    except (ZoneInfoNotFoundError, ValueError):
        return instant.astimezone(ZoneInfo("Europe/Moscow")).strftime("%Y-%m-%d")


def today_key(time_zone: str = "Europe/Moscow") -> str:
    return date_key_in_timezone(time_zone)


def shift_date_key(date_key: str, days: int) -> str:
    value = date.fromisoformat(date_key) + timedelta(days=days)
    return value.isoformat()


def start_of_week_key(date_key: str) -> str:
    value = date.fromisoformat(date_key)
    return (value - timedelta(days=(value.weekday()))).isoformat()


def week_range(time_zone: str, from_key: str | None = None, to_key: str | None = None) -> dict:
    today = today_key(time_zone)
    start = from_key if from_key and is_date_key(from_key) else start_of_week_key(today)
    end = to_key if to_key and is_date_key(to_key) else today
    return {"from": start, "to": end, "today": today}


def valid_timezone(value: str) -> bool:
    try:
        ZoneInfo(value)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False
