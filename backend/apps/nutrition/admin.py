"""Django admin registration for nutrition models."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

from django.contrib import admin

from apps.common.timeutil import now_ms

from .models import FoodItem
from .validation import normalize_food_name


def _format_ms(value) -> str:
    if value in (None, "", 0):
        return "—"
    try:
        dt = datetime.fromtimestamp(int(value) / 1000.0, tz=dt_timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OverflowError):
        return str(value)


@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "scope_column",
        "owner",
        "default_unit",
        "calories",
        "protein",
        "fat",
        "carbs",
        "is_active",
        "created_column",
        "updated_column",
    )
    list_display_links = ("name",)
    list_filter = ("is_active", "default_unit", "owner")
    search_fields = ("id", "name", "normalized_name")
    ordering = ("name",)
    readonly_fields = ("normalized_name", "created_column", "updated_column")
    fields = (
        "name",
        "normalized_name",
        "owner",
        "default_unit",
        "calories",
        "protein",
        "fat",
        "carbs",
        "is_active",
        "created_column",
        "updated_column",
    )

    @admin.display(description="Scope", ordering="owner")
    def scope_column(self, obj: FoodItem) -> str:
        return "Common" if obj.owner_id is None else "Personal"

    @admin.display(description="Created", ordering="created_at")
    def created_column(self, obj: FoodItem) -> str:
        return _format_ms(obj.created_at)

    @admin.display(description="Updated", ordering="updated_at")
    def updated_column(self, obj: FoodItem) -> str:
        return _format_ms(obj.updated_at)

    def save_model(self, request, obj: FoodItem, form, change) -> None:
        timestamp = now_ms()
        if not change:
            obj.created_at = obj.created_at or timestamp
        obj.updated_at = timestamp
        obj.normalized_name = normalize_food_name(obj.name)
        super().save_model(request, obj, form, change)
