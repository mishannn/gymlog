"""Value parsing, canonicalization and checksum helpers for the legacy ETL."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from typing import Any

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1


class ValidationProblem(Exception):
    """A source value cannot be safely mapped to the target schema."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def require_text(
    value: Any,
    field: str,
    *,
    max_length: int | None = None,
    non_empty: bool = False,
) -> str:
    if value is None:
        raise ValidationProblem("missing_required", f"{field} is required")
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationProblem("invalid_text", f"{field} is not valid UTF-8") from None
    if not isinstance(value, str):
        raise ValidationProblem("invalid_type", f"{field} must be text")
    if non_empty and value == "":
        raise ValidationProblem("empty_required", f"{field} must not be empty")
    if max_length is not None and len(value) > max_length:
        raise ValidationProblem(
            "too_long", f"{field} exceeds maximum length {max_length}"
        )
    return value


def optional_text(
    value: Any,
    field: str,
    *,
    max_length: int | None = None,
    default: str | None | object = None,
) -> str | None:
    if value is None:
        if default is not _UNSET:
            return default  # type: ignore[return-value]
        return None
    return require_text(value, field, max_length=max_length)


_UNSET = object()


def require_bool(value: Any, field: str) -> bool:
    if value is None:
        raise ValidationProblem("missing_required", f"{field} is required")
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "t", "yes"):
            return True
        if low in ("0", "false", "f", "no"):
            return False
    raise ValidationProblem("invalid_bool", f"{field} must be a boolean")


def optional_bool(
    value: Any,
    field: str,
    *,
    default: bool | None = False,
) -> bool | None:
    if value is None:
        return default
    return require_bool(value, field)


def optional_int(
    value: Any,
    field: str,
    *,
    default: int | None = None,
) -> int | None:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValidationProblem("invalid_int", f"{field} must be an integer")
    if isinstance(value, int):
        result = value
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        result = int(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            result = int(text, 10)
        except ValueError:
            raise ValidationProblem("invalid_int", f"{field} must be an integer") from None
    else:
        raise ValidationProblem("invalid_int", f"{field} must be an integer")
    if result < INT64_MIN or result > INT64_MAX:
        raise ValidationProblem(
            "out_of_range", f"{field} is outside the 64-bit integer range"
        )
    return result


def require_int(value: Any, field: str) -> int:
    result = optional_int(value, field)
    if result is None:
        raise ValidationProblem("missing_required", f"{field} is required")
    return result


def optional_float(
    value: Any,
    field: str,
    *,
    default: float | None = None,
) -> float | None:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValidationProblem("invalid_float", f"{field} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationProblem("invalid_float", f"{field} must be a number") from None
    if not math.isfinite(number):
        raise ValidationProblem("invalid_float", f"{field} must be finite")
    return number


def require_float(value: Any, field: str) -> float:
    result = optional_float(value, field)
    if result is None:
        raise ValidationProblem("missing_required", f"{field} is required")
    return result


def parse_datetime(
    value: Any,
    field: str,
    *,
    nullable: bool = False,
    fallback_epoch: bool = False,
) -> datetime | None:
    if value is None:
        if nullable:
            return None
        if fallback_epoch:
            return EPOCH
        raise ValidationProblem("missing_required", f"{field} is required")
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            raise ValidationProblem("invalid_datetime", f"{field} is not a valid timestamp")
        number = float(value)
        if abs(number) >= 1e11:
            number = number / 1000.0
        try:
            dt = datetime.fromtimestamp(number, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            raise ValidationProblem(
                "invalid_datetime", f"{field} is not a valid timestamp"
            ) from None
    elif isinstance(value, str):
        text = value.strip()
        if text == "":
            if nullable:
                return None
            if fallback_epoch:
                return EPOCH
            raise ValidationProblem("missing_required", f"{field} is required")
        dt = None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in (
                "%Y-%m-%d %H:%M:%S %z",
                "%Y-%m-%d %H:%M:%S.%f %z",
                "%Y-%m-%d %H:%M:%S %z %Z",
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M:%S.%f",
                "%Y-%m-%d",
            ):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
        if dt is None:
            raise ValidationProblem("invalid_datetime", f"{field} is not a valid timestamp")
    else:
        raise ValidationProblem("invalid_datetime", f"{field} is not a valid timestamp")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def require_datetime(
    value: Any,
    field: str,
    *,
    fallback_epoch: bool = False,
) -> datetime:
    return parse_datetime(
        value, field, nullable=False, fallback_epoch=fallback_epoch
    )  # type: ignore[return-value]


def optional_datetime(value: Any, field: str) -> datetime | None:
    return parse_datetime(value, field, nullable=True)


def parse_json_value(
    value: Any,
    field: str,
    *,
    nullable: bool = False,
    default: Any = None,
    expect: type | None = None,
    has_default: bool = False,
) -> Any:
    if value is None:
        if nullable:
            return None
        if has_default:
            return default
        raise ValidationProblem("missing_required", f"{field} is required")
    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationProblem("invalid_json", f"{field} is not valid JSON") from None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError, RecursionError):
            raise ValidationProblem("invalid_json", f"{field} is not valid JSON") from None
    else:
        parsed = value
    if expect is not None and not isinstance(parsed, expect):
        raise ValidationProblem("invalid_json_type", f"{field} has an unexpected JSON type")
    return parsed


def canonical_datetime(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        parsed = parse_datetime(value, "timestamp")
    elif isinstance(value, datetime):
        parsed = value
    else:
        parsed = parse_datetime(value, "timestamp")
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (
        parsed.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_json_text(text: Any) -> Any:
    """Canonicalize a JSON document stored as raw text, preserving non-JSON text."""
    if text is None:
        return None
    if not isinstance(text, str):
        return text
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        return text
    try:
        return canonical_json(parsed)
    except (TypeError, ValueError):
        return text


def canonical_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return canonical_datetime(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite float")
        return value
    if isinstance(value, dict):
        return {str(k): canonical_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [canonical_value(v) for v in value]
    return value


def records_checksum(
    records: list[dict[str, Any]],
    fields: list[str],
    sort_keys: tuple[str, ...],
    json_text_fields: set[str] | None = None,
) -> str:
    json_text_fields = json_text_fields or set()
    projected: list[dict[str, Any]] = []
    for record in records:
        item: dict[str, Any] = {}
        for field in fields:
            value = record.get(field)
            if field in json_text_fields:
                value = canonical_json_text(value)
            else:
                value = canonical_value(value)
            item[field] = value
        projected.append(item)
    projected.sort(key=lambda row: tuple(str(row.get(key, "")) for key in sort_keys))
    payload = canonical_json(projected)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
