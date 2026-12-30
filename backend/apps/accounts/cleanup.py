"""Central user-data cleanup hooks for account deletion.

Training/nutrition/OAuth modules can either expose a documented service
function or register a hook with :func:`register_cleanup_hook`. Known service
functions are discovered safely at deletion time so modules that are not yet
present do not break account deletion.
"""

from __future__ import annotations

import importlib
import threading

from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import ProtectedError

_HOOKS: list = []
_HOOKS_LOCK = threading.RLock()

_SYSTEM_APPS = {
    "accounts",
    "auth",
    "admin",
    "contenttypes",
    "sessions",
    "messages",
    "staticfiles",
    "rest_framework",
}

# Optional service contracts accepted from domain modules.
_TRAINING_SERVICE_NAMES = (
    "delete_user_data",
    "delete_user_training_data",
    "cleanup_user_training",
    "purge_user_data",
)
_NUTRITION_SERVICE_NAMES = (
    "delete_user_data",
    "delete_user_nutrition_data",
    "cleanup_user_nutrition",
    "cleanup_user_nutrition_data",
)
_OAUTH_SERVICE_NAMES = (
    "revoke_user_grants",
    "revoke_user_oauth_grants",
    "delete_user_oauth_grants",
)


def register_cleanup_hook(hook) -> None:
    """Register a callable ``hook(user_id)`` executed inside account deletion."""
    if not callable(hook):
        raise TypeError("Cleanup hook must be callable")
    with _HOOKS_LOCK:
        if hook not in _HOOKS:
            _HOOKS.append(hook)


def unregister_cleanup_hook(hook) -> None:
    with _HOOKS_LOCK:
        if hook in _HOOKS:
            _HOOKS.remove(hook)


def clear_cleanup_hooks() -> None:
    with _HOOKS_LOCK:
        _HOOKS.clear()


def _call_optional_service(module_name: str, function_names: tuple[str, ...], user_id: str):
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None
    for name in function_names:
        func = getattr(module, name, None)
        if callable(func):
            return func(user_id)
    return None


def _iter_user_owned_models():
    """Yield concrete project models that hold rows owned by a user."""
    user_model = django_apps.get_model("accounts", "User")
    candidates = []
    for model in django_apps.get_models():
        app_label = model._meta.app_label
        if app_label in _SYSTEM_APPS:
            continue
        if model._meta.proxy or model._meta.abstract:
            continue
        if app_label == "oauth":
            name = model.__name__.lower()
            if not any(
                token in name
                for token in ("accesstoken", "refreshtoken", "consent", "authorizationcode")
            ):
                continue
        lookup = None
        for field in model._meta.concrete_fields:
            if field.is_relation and getattr(field, "related_model", None) is user_model:
                lookup = field.attname
                break
        if lookup is None:
            for field in model._meta.concrete_fields:
                if field.name in ("user_id", "owner_id"):
                    lookup = field.name
                    break
        if lookup is None:
            for field in model._meta.concrete_fields:
                if field.name in ("user", "owner") and not field.is_relation:
                    lookup = field.name
                    break
        if lookup is None:
            continue
        # Child rows first so PROTECT/deferred constraints do not leave orphans.
        priority = 0
        low = model._meta.model_name
        if any(token in low for token in ("item", "set", "entry", "secondary", "alias")):
            priority = 0
        elif "workout" in low or "meal" in low or "food" in low:
            priority = 1
        else:
            priority = 2
        candidates.append((priority, app_label, model._meta.model_name, model, lookup))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates


def _generic_cleanup(user_id: str) -> None:
    uid = str(user_id)
    pending = []
    for _priority, _app, _name, model, lookup in _iter_user_owned_models():
        pending.append((model, lookup))
    # Two passes: child models are sorted first, but retry deferred/protected
    # rows once the rest of the graph is gone.
    for attempt in range(2):
        still = []
        for model, lookup in pending:
            try:
                manager = model._default_manager
                filter_kwargs = {lookup: uid}
                qs = manager.filter(**filter_kwargs)
                if qs.exists():
                    qs.delete()
            except ProtectedError:
                still.append((model, lookup))
            except Exception:
                if attempt == 0:
                    still.append((model, lookup))
                else:
                    raise
        pending = still
        if not pending:
            break


def revoke_user_oauth_grants(user_id: str) -> None:
    """Delete OAuth access/refresh tokens, consents and authorization codes."""
    result = _call_optional_service("apps.oauth.services", _OAUTH_SERVICE_NAMES, str(user_id))
    if result is not None:
        return
    # Fallback: direct ORM cleanup for the OAuth token/consent models when the
    # OAuth service layer is not installed yet.
    user_model = django_apps.get_model("accounts", "User")
    for model in django_apps.get_models():
        if model._meta.app_label != "oauth" or model._meta.proxy or model._meta.abstract:
            continue
        low = model.__name__.lower()
        if not any(
            token in low
            for token in ("accesstoken", "refreshtoken", "consent", "authorizationcode")
        ):
            continue
        lookup = None
        for field in model._meta.concrete_fields:
            if field.is_relation and getattr(field, "related_model", None) is user_model:
                lookup = field.attname
                break
            if field.name in ("user_id",):
                lookup = field.name
                break
        if lookup:
            model._default_manager.filter(**{lookup: str(user_id)}).delete()


def cleanup_user_domain_data(user_id: str) -> None:
    """Remove every row owned by user_id across domain apps."""
    uid = str(user_id)
    with _HOOKS_LOCK:
        hooks = list(_HOOKS)
    for hook in hooks:
        hook(uid)
    _call_optional_service("apps.training.services", _TRAINING_SERVICE_NAMES, uid)
    _call_optional_service("apps.nutrition.services", _NUTRITION_SERVICE_NAMES, uid)
    revoke_user_oauth_grants(uid)
    _generic_cleanup(uid)


def delete_user_domain_data(user_id: str) -> None:
    """Public alias used by other modules/tests."""
    with transaction.atomic():
        cleanup_user_domain_data(user_id)
