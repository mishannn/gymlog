"""Input validation and small JSON-compatible helpers for the nutrition domain.

The rules intentionally mirror backend/internal/nutrition/*.go and the frontend
helpers in src/lib/nutrition.ts.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import math
import re
import uuid
from collections.abc import Mapping

from apps.common.errors import ToolError

MAX_FOOD_NAME_LENGTH = 120
MAX_NOTE_LENGTH = 2000
MAX_AMOUNT = 100_000
MAX_CALORIES = 10_000
MAX_MACRO = 1_000
MAX_MEAL_ITEMS = 100

VALID_UNITS = frozenset({"g", "ml", "pcs"})
VALID_MEAL_TYPES = frozenset({"breakfast", "lunch", "dinner", "snack"})
NUTRIENT_KEYS = ("calories", "protein", "fat", "carbs")

UNSET = object()

_date_key_re = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def tool_error(code: str, message: str, *, hint: str = "", candidates=None) -> ToolError:
    return ToolError(code, message, hint=hint, candidates=candidates)


def user_id_of(user) -> str:
    if isinstance(user, str):
        return user
    pk = getattr(user, "pk", None)
    if pk is not None:
        return str(pk)
    return str(user)


def as_string(value) -> str:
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


def as_float(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except (OverflowError, ValueError):
            return None
        if not math.isfinite(number):
            return None
        return number
    return None


def as_int(value) -> int | None:
    number = as_float(value)
    if number is None:
        return None
    return int(number)


def as_int64(value) -> int | None:
    return as_int(value)


def as_map(value) -> dict:
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def as_list(value) -> list:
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
    number = as_float(value)
    if number is not None and number != 0:
        return int(number)
    return now


def js_number_string(value) -> str:
    number = as_float(value)
    if number is None:
        return as_string(value)
    if math.isfinite(number) and number == int(number):
        return str(int(number))
    return f"{number:.10f}".rstrip("0").rstrip(".")


def deterministic_id(*parts: str) -> str:
    digest = hashlib.sha256("\x00".join(parts).encode("utf-8")).digest()
    data = bytearray(digest[:16])
    data[6] = (data[6] & 0x0F) | 0x40
    data[8] = (data[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(data)))


def merge_notes(server: str | None, client: str | None) -> str | None:
    left = (server or "").strip()
    right = (client or "").strip()
    if not left:
        return right or None
    if not right:
        return left
    if left == right:
        return left
    if right in left:
        return left
    if left in right:
        return right
    return left + "\n\n---\n\n" + right


def round_half_away(value: float, digits: int) -> float:
    if not math.isfinite(value):
        return value
    factor = 10**digits
    if value >= 0:
        return math.floor(value * factor + 0.5) / factor
    return math.ceil(value * factor - 0.5) / factor


def normalize_food_name(value) -> str:
    text = as_string(value).strip().lower().replace("ё", "е")
    return " ".join(text.split())


def valid_unit(unit) -> bool:
    return isinstance(unit, str) and unit in VALID_UNITS


def valid_meal_type(meal_type) -> bool:
    return isinstance(meal_type, str) and meal_type in VALID_MEAL_TYPES


def valid_time(value) -> bool:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return False
    if not all(ch.isdigit() and ch.isascii() for ch in (value[0], value[1], value[3], value[4])):
        return False
    hour = int(value[0:2])
    minute = int(value[3:5])
    return 0 <= hour <= 23 and 0 <= minute <= 59


def is_date_key(value) -> bool:
    if not isinstance(value, str) or not _date_key_re.match(value):
        return False
    try:
        _dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def validate_name(value) -> tuple[str, str]:
    name = " ".join(as_string(value).strip().split())
    if name == "":
        raise tool_error("INVALID_INPUT", "Food item name is required.")
    if len(name) > MAX_FOOD_NAME_LENGTH:
        raise tool_error("INVALID_INPUT", "Food item name must be at most 120 characters.")
    return name, normalize_food_name(name)


def validate_amount(value) -> float:
    amount = as_float(value)
    if (
        amount is None
        or not math.isfinite(amount)
        or amount <= 0
        or amount > MAX_AMOUNT
    ):
        raise tool_error(
            "INVALID_INPUT",
            "amount must be greater than 0 and at most 100000.",
        )
    return round_half_away(amount, 2)


def validate_note(value) -> str:
    note = as_string(value).strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise tool_error("INVALID_INPUT", "note must be at most 2000 characters.")
    return note


def validate_nutrient(key: str, value) -> float | None:
    if value is None:
        return None
    limit = MAX_CALORIES if key == "calories" else MAX_MACRO
    number = as_float(value)
    if (
        number is None
        or not math.isfinite(number)
        or number < 0
        or number > limit
    ):
        raise tool_error(
            "INVALID_INPUT",
            f"{key} must be between 0 and {float(limit):g}.",
        )
    return round_half_away(number, 1)


def parse_nutrient_patch(raw) -> dict[str, float | None]:
    """Return only nutrient keys present in *raw*.

    A present key with value None is an explicit clear, while an absent key
    means "keep the current value" on update.
    """
    if not isinstance(raw, Mapping):
        return {}
    patch: dict[str, float | None] = {}
    for key in NUTRIENT_KEYS:
        if key in raw:
            patch[key] = validate_nutrient(key, raw[key])
    return patch


def collect_nutrient_patch(
    nutrients=None,
    *,
    calories=UNSET,
    protein=UNSET,
    fat=UNSET,
    carbs=UNSET,
) -> dict[str, float | None]:
    raw: dict = {}
    if isinstance(nutrients, Mapping):
        raw.update(nutrients)
    for key, value in (
        ("calories", calories),
        ("protein", protein),
        ("fat", fat),
        ("carbs", carbs),
    ):
        if value is not UNSET:
            raw[key] = value
    return parse_nutrient_patch(raw)


def food_nutrients(food) -> dict[str, float | None]:
    return {key: getattr(food, key, None) for key in NUTRIENT_KEYS}


def apply_nutrient_patch(base: dict[str, float | None], patch: Mapping) -> dict[str, float | None]:
    result = {key: base.get(key) for key in NUTRIENT_KEYS}
    for key, value in patch.items():
        if key in result:
            result[key] = value
    return result
