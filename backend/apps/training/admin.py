"""Django admin for the exercise catalog and its reference vocabularies."""

from __future__ import annotations

from django.contrib import admin
from django.utils.html import format_html

from .models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
)


class ExerciseAliasInline(admin.TabularInline):
    model = ExerciseAlias
    extra = 0
    fields = ("alias", "normalized_alias", "locale", "user_id", "source")


class ExerciseSecondaryMuscleInline(admin.TabularInline):
    model = ExerciseSecondaryMuscleGroup
    extra = 0
    fields = ("muscle_group", "position")
    ordering = ("position",)


@admin.register(Exercise)
class ExerciseAdmin(admin.ModelAdmin):
    list_display = (
        "name_ru",
        "name_en",
        "scope",
        "primary_muscle_group",
        "equipment",
        "category",
        "is_active",
        "image_link",
        "gif_link",
        "updated_at",
    )
    list_filter = (
        "is_active",
        "is_custom",
        "owner_id",
        "primary_muscle_group",
        "equipment",
        "category",
    )
    search_fields = ("id", "dataset_id", "name_ru", "name_en", "search_text", "owner_id")
    list_select_related = ("primary_muscle_group", "equipment", "category", "target")
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (ExerciseSecondaryMuscleInline, ExerciseAliasInline)
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "id",
                    "dataset_id",
                    "owner_id",
                    "is_custom",
                    "is_active",
                )
            },
        ),
        ("Names", {"fields": ("name_en", "name_ru", "search_text")}),
        (
            "Classification",
            {
                "fields": (
                    "primary_muscle_group",
                    "equipment",
                    "category",
                    "target",
                )
            },
        ),
        (
            "Content",
            {
                "fields": (
                    "instructions_ru",
                    "image_url",
                    "media_url",
                    "attribution",
                )
            },
        ),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )

    @admin.display(description="Scope", ordering="owner_id")
    def scope(self, obj: Exercise) -> str:
        return "Common" if obj.owner_id is None else "Personal"

    @admin.display(description="Image")
    def image_link(self, obj: Exercise):
        if not obj.image_url:
            return "—"
        return format_html(
            '<a href="{}" target="_blank" rel="noreferrer">Open image</a>',
            obj.image_url,
        )

    @admin.display(description="GIF")
    def gif_link(self, obj: Exercise):
        if not obj.media_url:
            return "—"
        return format_html(
            '<a href="{}" target="_blank" rel="noreferrer">Open GIF</a>',
            obj.media_url,
        )


@admin.register(MuscleGroup)
class MuscleGroupAdmin(admin.ModelAdmin):
    list_display = ("label_ru", "label_en", "id", "sort_order")
    search_fields = ("id", "label_ru", "label_en")
    ordering = ("sort_order",)


@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ("label_ru", "label_en", "id", "kind", "sort_order")
    list_filter = ("kind",)
    search_fields = ("id", "label_ru", "label_en")
    ordering = ("sort_order",)


@admin.register(ExerciseCategory)
class ExerciseCategoryAdmin(admin.ModelAdmin):
    list_display = ("label_ru", "label_en", "id", "sort_order")
    search_fields = ("id", "label_ru", "label_en")
    ordering = ("sort_order",)


@admin.register(ExerciseTarget)
class ExerciseTargetAdmin(admin.ModelAdmin):
    list_display = ("label_ru", "label_en", "id")
    search_fields = ("id", "label_ru", "label_en")
    ordering = ("id",)


@admin.register(ExerciseAlias)
class ExerciseAliasAdmin(admin.ModelAdmin):
    list_display = ("alias", "normalized_alias", "locale", "exercise", "user_id", "source")
    list_filter = ("locale", "source")
    search_fields = ("alias", "normalized_alias", "exercise__name_ru", "exercise__name_en")
    raw_id_fields = ("exercise",)
    list_select_related = ("exercise",)
