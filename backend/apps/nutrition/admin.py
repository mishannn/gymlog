"""Django admin registration for nutrition models."""

from django.contrib import admin

from .models import FoodItem


@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "owner",
        "default_unit",
        "calories",
        "protein",
        "fat",
        "carbs",
        "is_active",
        "updated_at",
    )
    list_filter = ("is_active", "default_unit")
    search_fields = ("id", "name", "normalized_name")
    ordering = ("id",)
