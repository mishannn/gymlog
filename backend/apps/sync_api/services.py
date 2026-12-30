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


def validate_sync_shape(payload: Mapping) -> None:
    """Validate the complete sync payload shape like Go ``ValidateShape``.

    Delegates to the training sync validator, which already covers the full
    combined payload (training, nutrition and all tombstone id lists).
    """
    training_services.validate_sync_shape(payload)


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
