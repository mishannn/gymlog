"""JSON-compatible value helpers and identifiers for the training domain."""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from collections.abc import Mapping


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def public_uuid() -> str:
    return str(uuid.uuid4())


def user_id_of(user) -> str:
    """Accept a user id string or a user object and return its string id."""
    if isinstance(user, str):
        return user
    pk = getattr(user, "pk", None)
    if pk is not None:
        return str(pk)
    return str(user)


def as_str(value) -> str:
    """Mirror Go jsonutil.AsString for JSON-decoded values."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isfinite(value) and value == int(value):
            return str(int(value))
        return str(value)
    return ""


def as_float(value) -> tuple[float, bool]:
    """Mirror Go jsonutil.AsFloat: only JSON numbers (not bool/str)."""
    if isinstance(value, bool) or value is None:
        return 0.0, False
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except (OverflowError, ValueError):
            return 0.0, False
        if not math.isfinite(number):
            return 0.0, False
        return number, True
    return 0.0, False


def number_value(value) -> tuple[object, bool]:
    """Mirror Go jsonutil.NumberValue: returns the original numeric value."""
    if isinstance(value, bool) or value is None:
        return None, False
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return None, False
        return value, True
    return None, False


def as_int(value) -> tuple[int, bool]:
    number, ok = as_float(value)
    if not ok:
        return 0, False
    return int(number), True


def as_int64(value) -> tuple[int, bool]:
    return as_int(value)


def as_map(value) -> dict:
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def as_slice(value) -> list:
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def truthy(value) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value != ""
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) > 0
    return True


def int_or_now(value, now: int) -> int:
    if value is None:
        return now
    number, ok = as_float(value)
    if ok and number != 0:
        return int(number)
    return now


def js_number_string(value) -> str:
    number, ok = as_float(value)
    if not ok:
        return as_str(value)
    if number == int(number):
        return str(int(number))
    return f"{number:.10f}".rstrip("0").rstrip(".")


def deterministic_id(*parts: str) -> str:
    digest = hashlib.sha256("\x00".join(parts).encode("utf-8")).digest()
    data = bytearray(digest[:16])
    data[6] = (data[6] & 0x0F) | 0x40
    data[8] = (data[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(data)))


def unique_strings(values) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def string_ptr_if(value) -> str | None:
    if isinstance(value, str):
        return value
    return None


def ptr_equal(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return left == right


def is_false_strict(value) -> bool:
    return isinstance(value, bool) and value is False


def parse_instructions(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value != "":
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            return []
        if isinstance(parsed, list):
            return parsed
    return []


def round_even_1(value: float) -> float:
    return round(value * 10) / 10


def chunked(items: list, size: int):
    for index in range(0, len(items), size):
        yield items[index : index + size]
