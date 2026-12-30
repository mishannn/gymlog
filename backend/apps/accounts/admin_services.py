"""Admin workout integration with the training app (safe discovery).

The training module may expose a service hook named
``admin_set_workout_deleted(workout_id, restore: bool)``. When it does not,
this module falls back to the training ``Workout`` model and its
``deleted_at`` field.
"""

from __future__ import annotations

import importlib

from django.apps import apps as django_apps
from django.utils import timezone

from apps.common.errors import HTTPError
from apps.common.timeutil import now_ms

from .audit import record_admin_audit
from .models import User


def find_workout_model():
    try:
        app_config = django_apps.get_app_config("training")
    except LookupError:
        return None
    model = None
    for candidate in app_config.get_models():
        if candidate._meta.model_name == "workout":
            model = candidate
            break
    if model is None:
        for candidate in app_config.get_models():
            field_names = {f.name for f in candidate._meta.concrete_fields}
            if {"deleted_at", "date"} <= field_names and any(
                name in field_names for name in ("user", "user_id", "owner", "owner_id")
            ):
                model = candidate
                break
    return model


def _field_names(model) -> set[str]:
    return {f.name for f in model._meta.concrete_fields}


def _user_lookup(model):
    user_model = User
    for field in model._meta.concrete_fields:
        if field.is_relation and getattr(field, "related_model", None) is user_model:
            return field.name, field.attname, True
    names = _field_names(model)
    for name in ("user_id", "owner_id", "user", "owner"):
        if name in names:
            return name, name, False
    return None


def workout_queryset(filters: dict | None = None):
    model = find_workout_model()
    if model is None:
        return None
    filters = filters or {}
    qs = model._default_manager.all()
    names = _field_names(model)
    email = (filters.get("email") or "").strip()
    if email:
        lookup = _user_lookup(model)
        if lookup:
            field_name, attname, is_relation = lookup
            if is_relation:
                qs = qs.filter(**{f"{field_name}__email__icontains": email})
            else:
                ids = list(User.objects.filter(email__icontains=email).values_list("id", flat=True))
                qs = qs.filter(**{f"{attname}__in": ids})
    date = (filters.get("date") or "").strip()
    if date and "date" in names:
        qs = qs.filter(date=date)
    workout_id = (filters.get("id") or "").strip()
    if workout_id:
        qs = qs.filter(pk=workout_id)
    status = (filters.get("status") or "").strip()
    if status == "deleted" and "deleted_at" in names:
        qs = qs.filter(deleted_at__isnull=False)
    elif status == "active" and "deleted_at" in names:
        qs = qs.filter(deleted_at__isnull=True)
    ordering = []
    if "date" in names:
        ordering.append("-date")
    if "created_at" in names:
        ordering.append("-created_at")
    if ordering:
        qs = qs.order_by(*ordering)
    return qs


def admin_workout_rows(filters: dict | None = None, limit: int = 1000) -> list:
    qs = workout_queryset(filters)
    if qs is None:
        return []
    return list(qs[:limit])


def admin_workout_detail(workout_id: str):
    model = find_workout_model()
    if model is None:
        return None
    return model._default_manager.filter(pk=str(workout_id)).first()


def set_workout_deleted(actor, workout_id: str, restore: bool = False, ip_address: str | None = None):
    workout_id = str(workout_id)
    actor_id = str(getattr(actor, "id", actor or ""))
    service_result = None
    service_called = False
    try:
        training_services = importlib.import_module("apps.training.services")
    except ModuleNotFoundError:
        training_services = None
    if training_services is not None:
        for name in ("admin_set_workout_deleted", "admin_workout_set_deleted"):
            func = getattr(training_services, name, None)
            if callable(func):
                service_result = func(workout_id, restore)
                service_called = True
                break
        if not service_called:
            func = getattr(training_services, "admin_restore_workout" if restore else "admin_soft_delete_workout", None)
            if callable(func):
                service_result = func(workout_id)
                service_called = True
    model = find_workout_model()
    workout = None
    if model is not None:
        workout = model._default_manager.filter(pk=workout_id).first()
    if not service_called and model is not None and workout is not None:
        admin_set_workout_deleted(workout_id, restore)
        workout = model._default_manager.filter(pk=workout_id).first()
    if service_result is not None and workout is None and not isinstance(service_result, bool):
        workout = service_result
    if workout is None:
        if not service_called and service_result is None:
            raise HTTPError(404, "NOT_FOUND", "Workout not found.")
        if model is not None:
            workout = model._default_manager.filter(pk=workout_id).first()
    if workout is None:
        # Service handled it but we still need a date/user for the audit row.
        record_admin_audit(
            actor_user_id=actor_id,
            action="workout.restore" if restore else "workout.delete",
            target_type="workout",
            target_id=workout_id,
            detail=None,
            ip_address=ip_address,
        )
        return None
    names = _field_names(model) if model is not None else set()
    detail = {}
    if hasattr(workout, "date"):
        detail["date"] = getattr(workout, "date")
    lookup = _user_lookup(model) if model is not None else None
    if lookup:
        uid = getattr(workout, lookup[1], "") if lookup[2] else getattr(workout, lookup[1], "")
        if uid:
            detail["userId"] = str(uid)
    record_admin_audit(
        actor_user_id=actor_id,
        action="workout.restore" if restore else "workout.delete",
        target_type="workout",
        target_id=workout_id,
        detail=detail or None,
        ip_address=ip_address,
    )
    return workout


def admin_set_workout_deleted(workout_id: str, restore: bool) -> None:
    """Fallback low-level model update used when only model fields exist."""
    workout = admin_workout_detail(workout_id)
    if workout is None:
        raise HTTPError(404, "NOT_FOUND", "Workout not found.")
    model = type(workout)
    names = _field_names(model)
    new_value = None
    if not restore:
        field = model._meta.get_field("deleted_at")
        if field.get_internal_type() in ("BigIntegerField", "IntegerField", "PositiveBigIntegerField"):
            new_value = now_ms()
        else:
            new_value = timezone.now()
    setattr(workout, "deleted_at", new_value)
    update_fields = ["deleted_at"]
    if "updated_at" in names:
        try:
            setattr(workout, "updated_at", now_ms() if model._meta.get_field("updated_at").get_internal_type() in ("BigIntegerField", "IntegerField") else timezone.now())
        except Exception:
            pass
        update_fields.append("updated_at")
    workout.save(update_fields=update_fields)
    return workout


def workouts_counts() -> dict:
    model = find_workout_model()
    if model is None:
        return {"workouts": 0, "deleted_workouts": 0}
    total = model._default_manager.count()
    deleted = 0
    if "deleted_at" in _field_names(model):
        deleted = model._default_manager.filter(deleted_at__isnull=False).count()
    return {"workouts": total, "deleted_workouts": deleted}
