"""Training and exercise catalog models.

The schema is a clean Django design. External/protocol identifiers are kept as
strings (dataset exercises use ``ds-<dataset id>``; sync records carry their
client UUIDs), while all protocol timestamps are epoch milliseconds stored as
BIGINT. Domain services accept user ids as strings (or user objects through
``user_id_of``) so there is no tight coupling to the accounts app.
"""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Q


def public_uuid() -> str:
    return str(uuid.uuid4())


class MuscleGroup(models.Model):
    id = models.CharField(primary_key=True, max_length=64)
    label_ru = models.CharField(max_length=200)
    label_en = models.CharField(max_length=200)
    hint_ru = models.TextField(null=True, blank=True)
    sort_order = models.IntegerField()
    growth_base = models.IntegerField(null=True, blank=True)
    size_weight = models.FloatField(null=True, blank=True)

    class Meta:
        db_table = "training_muscle_groups"
        ordering = ["sort_order"]

    def __str__(self) -> str:
        return self.label_ru


class Equipment(models.Model):
    id = models.CharField(primary_key=True, max_length=64)
    label_ru = models.CharField(max_length=200)
    label_en = models.CharField(max_length=200)
    kind = models.CharField(max_length=32)
    sort_order = models.IntegerField()

    class Meta:
        db_table = "training_equipment"
        ordering = ["sort_order"]

    def __str__(self) -> str:
        return self.label_ru


class ExerciseCategory(models.Model):
    id = models.CharField(primary_key=True, max_length=64)
    label_ru = models.CharField(max_length=200)
    label_en = models.CharField(max_length=200)
    sort_order = models.IntegerField()

    class Meta:
        db_table = "training_exercise_categories"
        ordering = ["sort_order"]

    def __str__(self) -> str:
        return self.label_ru


class ExerciseTarget(models.Model):
    id = models.CharField(primary_key=True, max_length=64)
    label_ru = models.CharField(max_length=200)
    label_en = models.CharField(max_length=200)

    class Meta:
        db_table = "training_exercise_targets"
        ordering = ["id"]

    def __str__(self) -> str:
        return self.label_ru


class Exercise(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    dataset_id = models.CharField(max_length=64, null=True, blank=True, unique=True)
    owner_id = models.CharField(max_length=64, null=True, blank=True)
    name_en = models.TextField()
    name_ru = models.TextField()
    search_text = models.TextField()
    primary_muscle_group = models.ForeignKey(
        MuscleGroup,
        on_delete=models.PROTECT,
        related_name="exercises",
    )
    equipment = models.ForeignKey(
        Equipment,
        on_delete=models.PROTECT,
        related_name="exercises",
    )
    category = models.ForeignKey(
        ExerciseCategory,
        on_delete=models.PROTECT,
        related_name="exercises",
    )
    target = models.ForeignKey(
        ExerciseTarget,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="exercises",
    )
    instructions_ru = models.JSONField(default=list, blank=True)
    image_url = models.TextField(
        null=True, blank=True, verbose_name="Image URL (preview)"
    )
    media_url = models.TextField(
        null=True, blank=True, verbose_name="GIF / video URL"
    )
    attribution = models.TextField(null=True, blank=True)
    is_custom = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    class Meta:
        db_table = "training_exercises"
        indexes = [
            models.Index(fields=["primary_muscle_group"], name="tr_ex_primary_idx"),
            models.Index(fields=["equipment"], name="tr_ex_equipment_idx"),
            models.Index(fields=["category"], name="tr_ex_category_idx"),
            models.Index(fields=["owner_id"], name="tr_ex_owner_idx"),
            models.Index(fields=["is_active", "owner_id"], name="tr_ex_active_owner_idx"),
        ]

    def __str__(self) -> str:
        return self.name_ru or self.name_en


class ExerciseAlias(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    exercise = models.ForeignKey(
        Exercise,
        on_delete=models.CASCADE,
        related_name="aliases",
    )
    alias = models.TextField()
    normalized_alias = models.TextField()
    locale = models.CharField(max_length=16)
    user_id = models.CharField(max_length=64, null=True, blank=True)
    source = models.CharField(max_length=32)

    class Meta:
        db_table = "training_exercise_aliases"
        indexes = [
            models.Index(fields=["exercise"], name="tr_alias_exercise_idx"),
            models.Index(fields=["normalized_alias"], name="tr_alias_norm_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["exercise", "normalized_alias", "user_id"],
                condition=Q(user_id__isnull=False),
                name="tr_alias_user_uniq",
            ),
            models.UniqueConstraint(
                fields=["exercise", "normalized_alias"],
                condition=Q(user_id__isnull=True),
                name="tr_alias_global_uniq",
            ),
        ]


class ExerciseSecondaryMuscleGroup(models.Model):
    exercise = models.ForeignKey(
        Exercise,
        on_delete=models.CASCADE,
        related_name="secondary_muscle_links",
    )
    muscle_group = models.ForeignKey(
        MuscleGroup,
        on_delete=models.PROTECT,
        related_name="secondary_exercise_links",
    )
    position = models.IntegerField()

    class Meta:
        db_table = "training_exercise_secondary_muscles"
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(
                fields=["exercise", "muscle_group"],
                name="tr_sec_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["exercise"], name="tr_sec_exercise_idx"),
            models.Index(fields=["muscle_group"], name="tr_sec_group_idx"),
        ]


class Workout(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    user_id = models.CharField(max_length=64)
    date = models.CharField(max_length=10)
    start_time = models.CharField(max_length=16, null=True, blank=True)
    end_time = models.CharField(max_length=16, null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()
    deleted_at = models.BigIntegerField(null=True, blank=True)
    source = models.CharField(max_length=32, default="web")

    class Meta:
        db_table = "training_workouts"
        indexes = [
            models.Index(fields=["user_id", "date"], name="tr_workout_user_date_idx"),
            models.Index(fields=["user_id", "updated_at"], name="tr_workout_user_upd_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.date} {self.id}"


class WorkoutExercise(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    workout = models.ForeignKey(
        Workout,
        on_delete=models.CASCADE,
        related_name="exercises",
    )
    exercise = models.ForeignKey(
        Exercise,
        on_delete=models.PROTECT,
        related_name="workout_entries",
    )
    position = models.IntegerField()
    snapshot = models.JSONField(null=True, blank=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    class Meta:
        db_table = "training_workout_exercises"
        constraints = [
            models.UniqueConstraint(
                fields=["workout", "exercise"],
                name="tr_wentry_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["workout"], name="tr_wentry_workout_idx"),
            models.Index(fields=["exercise"], name="tr_wentry_exercise_idx"),
        ]


class WorkoutSet(models.Model):
    id = models.CharField(primary_key=True, max_length=64, default=public_uuid, editable=False)
    workout = models.ForeignKey(
        Workout,
        on_delete=models.CASCADE,
        related_name="sets",
    )
    exercise = models.ForeignKey(
        Exercise,
        on_delete=models.PROTECT,
        related_name="workout_sets",
    )
    position = models.IntegerField()
    weight_kg = models.FloatField()
    reps = models.IntegerField()
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()
    deleted_at = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "training_workout_sets"
        indexes = [
            models.Index(fields=["workout"], name="tr_set_workout_idx"),
            models.Index(fields=["exercise"], name="tr_set_exercise_idx"),
            models.Index(
                fields=["workout", "exercise"], name="tr_set_workout_exercise_idx"
            ),
        ]


class UserProfile(models.Model):
    user_id = models.CharField(primary_key=True, max_length=64)
    timezone = models.CharField(max_length=64)
    units = models.CharField(max_length=16)
    experience = models.CharField(max_length=20)
    mode = models.CharField(max_length=20)
    days_per_week = models.IntegerField()
    focus_groups = models.JSONField(default=list, blank=True)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    class Meta:
        db_table = "training_user_profiles"

    def __str__(self) -> str:
        return self.user_id
