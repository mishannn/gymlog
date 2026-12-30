"""MCP cross-cutting services: idempotency, confirmations, audit and undo.

Semantics mirror ``backend/internal/idempotency`` and
``backend/internal/audit``: every write runs inside one transaction together
with its idempotency key and audit row; errors roll the whole transaction back
(so failed calls are not cached and consumed confirm tokens stay unused).
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from typing import Any, Callable, Mapping

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.common.errors import ToolError
from apps.common.timeutil import now_ms
from apps.accounts.models import RateLimit
from apps.nutrition import services as nutrition
from apps.training import services as training
from apps.training.models import WorkoutSet

from .models import IdempotencyKey, McpAudit, PendingAction

PENDING_IDEMPOTENCY = "__pending__"
PENDING_TTL_MS = 5 * 60 * 1000
IN_PROGRESS_TTL_MS = 60_000
MAX_REQUEST_ID_LENGTH = 255
MAX_CONFIRM_TOKEN_LENGTH = 64


def _json_marshal(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def _json_object(text: str | None) -> dict:
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if isinstance(parsed, Mapping):
        return dict(parsed)
    return {}


def _as_str(value: Any) -> str:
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


def _as_map(value: Any) -> dict:
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def require_request_id(value: Any) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ToolError("INVALID_INPUT", "request_id is required for any write tool.")
    normalized = value.strip()
    if len(normalized) > MAX_REQUEST_ID_LENGTH:
        raise ToolError(
            "INVALID_INPUT",
            f"request_id must be at most {MAX_REQUEST_ID_LENGTH} characters.",
        )
    return normalized


def with_idempotency(
    user_id: str,
    request_id: str,
    tool: str,
    fn: Callable[[], dict],
) -> dict:
    """Run *fn* in a transaction keyed by (user, request_id).

    A stored successful result is replayed with ``duplicate=true``. A failed
    call rolls back the pending key and everything *fn* wrote.
    """
    uid = str(user_id)
    with transaction.atomic():
        return _with_idempotency_tx(uid, request_id, tool, fn)


def _with_idempotency_tx(
    uid: str,
    request_id: str,
    tool: str,
    fn: Callable[[], dict],
) -> dict:
    now = now_ms()
    key = IdempotencyKey.objects.filter(user_id=uid, request_id=request_id).first()
    if key is None:
        key, created = IdempotencyKey.objects.get_or_create(
            user_id=uid,
            request_id=request_id,
            defaults={
                "tool": tool,
                "response_json": PENDING_IDEMPOTENCY,
                "created_at": now,
            },
        )
        if created:
            result = fn()
            if not isinstance(result, dict):
                result = {}
            stored = _json_marshal(result)
            IdempotencyKey.objects.filter(user_id=uid, request_id=request_id).update(
                response_json=stored
            )
            out = dict(result)
            out["duplicate"] = False
            return out
    if key.tool != tool:
        raise ToolError(
            "DUPLICATE_REQUEST_MISMATCH",
            "request_id has already been used for " + key.tool + ".",
        )
    if key.response_json == PENDING_IDEMPOTENCY:
        if now - int(key.created_at) < IN_PROGRESS_TTL_MS:
            raise ToolError(
                "DUPLICATE_REQUEST_IN_PROGRESS",
                "A request with this request_id is already in progress. Try again later.",
            )
        IdempotencyKey.objects.filter(user_id=uid, request_id=request_id).delete()
        return _with_idempotency_tx(uid, request_id, tool, fn)
    try:
        stored = json.loads(key.response_json)
    except (TypeError, ValueError) as exc:
        raise ToolError("INTERNAL", "Invalid stored idempotency response.") from exc
    if not isinstance(stored, dict):
        stored = {}
    stored["duplicate"] = True
    return stored


def create_confirm(user_id: str, action: str, payload: Mapping | None = None) -> dict:
    token = str(uuid.uuid4())
    now = now_ms()
    expires_at = now + PENDING_TTL_MS
    PendingAction.objects.create(
        id=token,
        user_id=str(user_id),
        action=action,
        payload_json=_json_marshal(dict(payload or {})),
        expires_at=expires_at,
    )
    return {"token": token, "expiresAt": expires_at}


def create_delete_workout_confirm(user_id: str, workout_id: str) -> dict:
    return create_confirm(user_id, "delete_workout", {"workoutId": workout_id})


def consume_confirm_token(user_id: str, token: str, action: str) -> dict:
    uid = str(user_id)
    if not isinstance(token, str) or token == "" or len(token) > MAX_CONFIRM_TOKEN_LENGTH:
        raise ToolError("CONFIRM_INVALID", "The confirmation token is invalid.")
    row = PendingAction.objects.filter(id=token, user_id=uid).first()
    if row is None or row.action != action:
        raise ToolError("CONFIRM_INVALID", "The confirmation token is invalid.")
    if row.consumed_at is not None:
        raise ToolError("CONFIRM_INVALID", "The confirmation token has already been used.")
    if int(row.expires_at) < now_ms():
        raise ToolError(
            "CONFIRM_EXPIRED",
            "The confirmation token has expired (TTL 5 minutes).",
        )
    now = now_ms()
    affected = PendingAction.objects.filter(
        id=token,
        user_id=uid,
        consumed_at__isnull=True,
    ).update(consumed_at=now)
    if affected == 0:
        raise ToolError("CONFIRM_INVALID", "The confirmation token has already been used.")
    return _json_object(row.payload_json)


_SECRET_KEY_PARTS = ("token", "password", "passwd", "secret", "authorization")


def _sanitize_audit_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        cleaned = {}
        for key, item in value.items():
            lower = str(key).lower()
            if any(part in lower for part in _SECRET_KEY_PARTS):
                continue
            cleaned[key] = _sanitize_audit_value(item)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize_audit_value(item) for item in value]
    return value


def record_mcp_audit(
    user_id: str,
    client_id: str | None,
    tool: str,
    args: Any,
    result_summary: str | None,
    before: Mapping | None = None,
    after: Mapping | None = None,
) -> McpAudit:
    uid = str(user_id)
    args_json = _json_marshal(_sanitize_audit_value(args if args is not None else {}))
    before_json = None
    if isinstance(before, Mapping) and len(before) > 0:
        before_json = _json_marshal(_sanitize_audit_value(before))
    after_json = None
    if isinstance(after, Mapping) and len(after) > 0:
        after_json = _json_marshal(_sanitize_audit_value(after))
    summary = None
    if result_summary is not None and str(result_summary).strip() != "":
        summary = str(result_summary)
    created_at = now_ms()
    latest = (
        McpAudit.objects.filter(user_id=uid)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if latest is not None and created_at <= int(latest):
        created_at = int(latest) + 1
    return McpAudit.objects.create(
        id=str(uuid.uuid4()),
        user_id=uid,
        client_id=client_id,
        tool=tool,
        args_json=args_json,
        result_summary=summary,
        before_json=before_json,
        after_json=after_json,
        created_at=created_at,
    )


def undo_last_change(user_id: str) -> dict:
    """Roll back the latest completed MCP write for *user_id* (Go semantics)."""
    uid = str(user_id)
    with transaction.atomic():
        row = (
            McpAudit.objects.filter(user_id=uid)
            .exclude(tool="undo_last_change")
            .exclude(result_summary="undone")
            .order_by("-created_at")
            .first()
        )
        if row is None:
            raise ToolError("NOT_FOUND", "There are no MCP changes to undo.")
        before = _json_object(row.before_json)
        after = _json_object(row.after_json)
        target = after if len(after) > 0 else before
        if len(target) == 0:
            raise ToolError("NOT_FOUND", "The last change has no snapshot to undo.")
        kind = _as_str(target.get("kind"))
        applied = False
        if kind == "workout":
            if len(before) == 0:
                target_workout = _as_map(_as_map(target.get("workout")).get("workout"))
                workout_id = _as_str(target_workout.get("id"))
                if workout_id == "":
                    raise ToolError("NOT_FOUND", "The last change has no snapshot to undo.")
                training.hard_delete_workout(uid, workout_id)
                applied = True
            elif _as_str(before.get("kind")) == "workout":
                training.restore_workout(uid, _as_map(before.get("workout")))
                applied = True
        elif kind == "set":
            if len(before) == 0:
                set_map = _as_map(target.get("set"))
                set_id = _as_str(set_map.get("id"))
                if set_id == "" or training.set_snapshot(uid, set_id) is None:
                    raise ToolError("NOT_FOUND", "Cannot undo: set not found.")
                training.hard_delete_set(set_id, user_id=uid)
                applied = True
            elif _as_str(before.get("kind")) == "set":
                snapshot_set = _as_map(before.get("set"))
                set_id = _as_str(snapshot_set.get("id"))
                workout_id = _as_str(snapshot_set.get("workoutId"))
                if set_id == "" or workout_id == "":
                    raise ToolError("NOT_FOUND", "Cannot undo: invalid set snapshot.")
                if training.workout_snapshot(uid, workout_id) is None:
                    raise ToolError("NOT_FOUND", "Cannot undo: workout not found.")
                if training.set_snapshot(uid, set_id) is None:
                    if WorkoutSet.objects.filter(pk=set_id).exists():
                        raise ToolError("NOT_FOUND", "Cannot undo: set not found.")
                training.restore_set(before, user_id=uid)
                applied = True
        elif kind == "exercise":
            exercise_id = _as_str(target.get("exerciseId"))
            if exercise_id != "":
                training.undo_custom_exercise(uid, exercise_id)
                applied = True
        elif kind == "profile":
            if len(before) > 0 and _as_str(before.get("kind")) == "profile":
                training.restore_profile_snapshot(uid, _as_map(before.get("profile")))
                applied = True
        elif kind == "food_item":
            item_id = _as_str(_as_map(target.get("foodItem")).get("id"))
            if item_id == "":
                raise ToolError("NOT_FOUND", "Cannot undo: food item not found.")
            if len(before) == 0:
                nutrition.undo_create_food_item(uid, item_id)
                applied = True
            elif _as_str(before.get("kind")) == "food_item":
                if nutrition.food_item_snapshot(uid, item_id) is None:
                    raise ToolError("NOT_FOUND", "Cannot undo: food item not found.")
                nutrition.restore_food_item_snapshot(uid, before)
                applied = True
        elif kind == "meal":
            meal = _as_map(target.get("meal"))
            meal_id = _as_str(meal.get("id"))
            if meal_id == "":
                raise ToolError("NOT_FOUND", "Cannot undo: meal not found.")
            if len(before) == 0:
                nutrition.hard_delete_meal(uid, meal_id)
                applied = True
            elif _as_str(before.get("kind")) == "meal":
                if nutrition.meal_snapshot(uid, meal_id) is None:
                    raise ToolError("NOT_FOUND", "Cannot undo: meal not found.")
                nutrition.restore_meal_snapshot(uid, before)
                applied = True
        if not applied:
            raise ToolError("NOT_FOUND", "The last change cannot be undone.")
        McpAudit.objects.filter(pk=row.pk).update(result_summary="undone")
        return {
            "ok": True,
            "undone_tool": row.tool,
            "undone_at": row.created_at,
            "kind": kind,
        }


def _mcp_rate_limit_key(user_id: str) -> str:
    return "mcp:user:" + hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()


def check_mcp_rate_limit(user_id: str, now: int | None = None) -> int:
    """Return Retry-After seconds when the user exceeded the MCP quota, else 0."""
    limit = getattr(settings, "MCP_RATE_LIMIT_PER_MINUTE", 300)
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 300
    if limit <= 0:
        return 0
    try:
        window_seconds = int(getattr(settings, "MCP_RATE_LIMIT_WINDOW_SECONDS", 60))
    except (TypeError, ValueError):
        window_seconds = 60
    window_ms = max(1, window_seconds) * 1000
    timestamp = int(now if now is not None else now_ms())
    key = _mcp_rate_limit_key(str(user_id))
    with transaction.atomic():
        row = RateLimit.objects.select_for_update().filter(key=key).first()
        if row is None:
            try:
                with transaction.atomic():
                    RateLimit.objects.create(
                        key=key,
                        attempts15=0,
                        window15_start=timestamp,
                        attempts60=1,
                        window60_start=timestamp,
                        attempts1440=0,
                        window1440_start=timestamp,
                        blocked_until=0,
                        updated_at=timestamp,
                    )
                return 0
            except IntegrityError:
                row = RateLimit.objects.select_for_update().filter(key=key).first()
                if row is None:
                    return 0
        if int(row.blocked_until or 0) > timestamp:
            return max(1, (int(row.blocked_until) - timestamp + 999) // 1000)
        if int(row.window60_start or 0) <= timestamp - window_ms:
            attempts = 1
            window_start = timestamp
        else:
            attempts = int(row.attempts60 or 0) + 1
            window_start = int(row.window60_start or timestamp)
        blocked_until = 0
        retry_after = 0
        if attempts > limit:
            blocked_until = timestamp + window_ms
            retry_after = max(1, (blocked_until - timestamp + 999) // 1000)
        RateLimit.objects.filter(pk=key).update(
            attempts60=attempts,
            window60_start=window_start,
            blocked_until=blocked_until,
            updated_at=timestamp,
        )
        return retry_after


def cleanup_user_mcp_data(user_id: str) -> dict:
    """Delete idempotency keys, pending actions and MCP audits for a user."""
    uid = str(user_id)
    with transaction.atomic():
        idempotency_deleted = IdempotencyKey.objects.filter(user_id=uid).delete()[0]
        pending_deleted = PendingAction.objects.filter(user_id=uid).delete()[0]
        audit_deleted = McpAudit.objects.filter(user_id=uid).delete()[0]
    return {
        "idempotency_keys": idempotency_deleted,
        "pending_actions": pending_deleted,
        "mcp_audit": audit_deleted,
    }


__all__ = [
    "PENDING_IDEMPOTENCY",
    "PENDING_TTL_MS",
    "check_mcp_rate_limit",
    "cleanup_user_mcp_data",
    "consume_confirm_token",
    "create_confirm",
    "create_delete_workout_confirm",
    "record_mcp_audit",
    "require_request_id",
    "undo_last_change",
    "with_idempotency",
]
