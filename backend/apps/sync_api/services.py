"""Sync adapter: combines the training and nutrition domain sync services.

The HTTP contract mirrors the Go backend's ``/api/sync`` handler and
``syncsvc`` service:

* GET returns one combined, camelCase state object with a single ``syncedAt``.
* POST validates the payload shape, then applies training and nutrition in one
  transaction and returns the resulting combined state.
* Omitting nutrition fields never clears nutrition data (legacy clients that
  only know about workouts keep working).
* Any ownership conflict raises a ``ToolError`` and rolls back both domains.
* Concurrent syncs for one user are serialized: row-level locking on
  PostgreSQL (``SELECT ... FOR UPDATE``) and an in-process per-user lock on
  backends without ``SELECT FOR UPDATE`` such as SQLite.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from contextlib import contextmanager
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction

from apps.common.errors import AuthError, ToolError
from apps.common.timeutil import now_ms
from apps.nutrition import services as nutrition_services
from apps.oauth import services as oauth_services
from apps.training import services as training_services
from apps.training.utils import user_id_of
from apps.training.utils import as_map as _as_map

SCOPE_READ = "gymlog:read"
SCOPE_WRITE = "gymlog:write"

MAX_WORKOUTS = 5000
MAX_EXERCISES = 200
MAX_SETS = 500
MAX_CUSTOM_EXERCISES = 5000
MAX_FOOD_ITEMS = 5000
MAX_MEALS = 5000
MAX_MEAL_ITEMS = 100
MAX_DELETED_IDS = 5000
MAX_ID_LENGTH = 200

DELETED_ID_KEYS = (
    "deletedWorkoutIds",
    "deletedSetIds",
    "deletedExerciseIds",
    "deletedMealIds",
    "deletedMealItemIds",
)

_user_locks_guard = threading.Lock()
_user_locks: dict[str, threading.RLock] = {}


def api_audience() -> str:
    """OAuth resource audience for the sync API (``<public base>/api``)."""
    base = str(
        getattr(settings, "PUBLIC_BASE_URL", "") or "http://localhost:8000"
    ).rstrip("/")
    return base + "/api"


def verify_access_token(token: str, audience: str, required_scopes):
    """Indirection around OAuth verification so tests can monkeypatch it.

    Resolves ``apps.oauth.services.verify_access_token`` dynamically, which
    also lets callers patch either module attribute.
    """
    return oauth_services.verify_access_token(token, audience, required_scopes)


def authenticate_bearer(request, required_scopes: list[str]):
    """Authenticate an Authorization: Bearer request without cookies."""
    header = request.headers.get("Authorization", "")
    if not isinstance(header, str):
        header = str(header or "")
    if not header.lower().startswith("bearer "):
        raise AuthError(401, "Bearer access token required.", challenge="Bearer")
    token = header[7:].strip()
    if token == "":
        raise AuthError(401, "Empty access token.", challenge="Bearer")
    return verify_access_token(token, api_audience(), required_scopes)


def _validate_id_list(data: Mapping, key: str) -> None:
    if key not in data or data.get(key) is None:
        return
    value = data.get(key)
    if not isinstance(value, (list, tuple)) or len(value) > MAX_DELETED_IDS:
        raise ToolError("INVALID_INPUT", key + " must be an array of ids.")
    for item in value:
        if (
            not isinstance(item, str)
            or len(item) < 1
            or len(item) > MAX_ID_LENGTH
        ):
            raise ToolError("INVALID_INPUT", key + " must be an array of ids.")


def validate_sync_shape(payload: Mapping) -> None:
    """Validate the complete sync payload shape like Go ``ValidateShape``.

    This runs in the HTTP/sync adapter before opening the transaction. The
    optional nutrition collections may be absent or null for legacy clients;
    when present they must match the API shape.
    """
    data = _as_map(payload)

    workouts = data.get("workouts")
    if not isinstance(workouts, (list, tuple)) or len(workouts) > MAX_WORKOUTS:
        raise ToolError(
            "INVALID_INPUT",
            "workouts must be an array of at most 5000 items.",
        )
    for bundle_raw in workouts:
        if not isinstance(bundle_raw, Mapping):
            raise ToolError("INVALID_INPUT", "Invalid workout bundle.")
        exercises = bundle_raw.get("exercises")
        if not isinstance(exercises, (list, tuple)) or len(exercises) > MAX_EXERCISES:
            raise ToolError(
                "INVALID_INPUT",
                "exercises must be an array of at most 200 items.",
            )
        for item_raw in exercises:
            if not isinstance(item_raw, Mapping):
                raise ToolError(
                    "INVALID_INPUT",
                    "sets must be an array of at most 500 items.",
                )
            sets = item_raw.get("sets")
            if not isinstance(sets, (list, tuple)) or len(sets) > MAX_SETS:
                raise ToolError(
                    "INVALID_INPUT",
                    "sets must be an array of at most 500 items.",
                )

    for key in DELETED_ID_KEYS:
        _validate_id_list(data, key)

    if "customExercises" in data and data.get("customExercises") is not None:
        value = data.get("customExercises")
        if (
            not isinstance(value, (list, tuple))
            or len(value) > MAX_CUSTOM_EXERCISES
        ):
            raise ToolError(
                "INVALID_INPUT",
                "customExercises must be an array of at most 5000 items.",
            )

    if "foodItems" in data and data.get("foodItems") is not None:
        value = data.get("foodItems")
        if not isinstance(value, (list, tuple)) or len(value) > MAX_FOOD_ITEMS:
            raise ToolError(
                "INVALID_INPUT",
                "foodItems must be an array of at most 5000 items.",
            )

    if "meals" in data and data.get("meals") is not None:
        meals = data.get("meals")
        if not isinstance(meals, (list, tuple)) or len(meals) > MAX_MEALS:
            raise ToolError(
                "INVALID_INPUT",
                "meals must be an array of at most 5000 items.",
            )
        for raw in meals:
            if not isinstance(raw, Mapping):
                raise ToolError("INVALID_INPUT", "Invalid meal bundle.")
            items = raw.get("items")
            if not isinstance(items, (list, tuple)) or len(items) > MAX_MEAL_ITEMS:
                raise ToolError(
                    "INVALID_INPUT",
                    "meal items must be an array of at most 100 items.",
                )


def validate_sync_payload(payload: Any) -> dict:
    """Return a plain dict payload after validating the JSON object shape."""
    if not isinstance(payload, Mapping):
        raise ToolError("INVALID_INPUT", "Invalid JSON body.")
    data = dict(payload)
    validate_sync_shape(data)
    return data


def get_full_sync_state(user_id) -> dict:
    """Return the complete state for both domains with one shared ``syncedAt``.

    Domain services each stamp their own ``syncedAt``; the HTTP/API contract
    has always exposed a single top-level value computed after all state has
    been read, matching Go ``GetFullSyncState``.
    """
    uid = user_id_of(user_id)
    training_state = training_services.get_sync_state(uid, include_deleted=True)
    nutrition_state = nutrition_services.get_sync_state(uid, include_deleted=True)
    return {
        "workouts": training_state["workouts"],
        "customExercises": training_state["customExercises"],
        "foodItems": nutrition_state["foodItems"],
        "meals": nutrition_state["meals"],
        "syncedAt": now_ms(),
    }


def _user_sync_lock(uid: str) -> threading.RLock:
    with _user_locks_guard:
        lock = _user_locks.get(uid)
        if lock is None:
            lock = threading.RLock()
            _user_locks[uid] = lock
        return lock


def _lock_user_row(uid: str) -> None:
    """Serialize concurrent syncs for one user on PostgreSQL (no-op SQLite)."""
    if not connection.features.has_select_for_update:
        return
    user_model = get_user_model()
    # Fetching the locked primary key row takes a FOR UPDATE row lock held
    # until the surrounding transaction commits or rolls back.
    list(
        user_model.objects.select_for_update()
        .filter(pk=uid)
        .only("pk")[:1]
    )


@contextmanager
def _serialized_sync_transaction(uid: str):
    with _user_sync_lock(uid):
        with transaction.atomic():
            _lock_user_row(uid)
            yield


def sync_all(user_id, payload: Mapping) -> dict:
    """Apply training + nutrition atomically and return the full sync state."""
    uid = user_id_of(user_id)
    data = validate_sync_payload(payload)
    with _serialized_sync_transaction(uid):
        training_services.apply_sync_training(uid, data)
        nutrition_services.apply_sync_nutrition(uid, data)
        return get_full_sync_state(uid)


# Convenient aliases used by HTTP/MCP adapters and tests.
apply_sync = sync_all
get_sync_state = get_full_sync_state
get_full_state = get_full_sync_state
