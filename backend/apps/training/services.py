"""Public training domain API used by HTTP, MCP, sync and account cleanup."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from .exercises import (
    Facets,
    Resolved,
    create_custom_exercise,
    deactivate_custom_exercise,
    find_facet_by,
    get_exercise_card,
    get_exercise_facets,
    list_custom_exercises,
    list_equipment_values,
    list_exercise_categories,
    list_muscle_groups,
    load_exercise_refs,
    load_exercise_rows,
    load_facets,
    load_secondary_groups,
    merge_custom_from_sync,
    resolve_exercise,
    search_exercises,
    to_exercise_ref,
    undo_custom_exercise,
    update_custom_exercise,
    upsert_custom_exercise,
)
from .models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
    UserProfile,
    Workout,
    WorkoutExercise,
    WorkoutSet,
)
from .normalization import (
    build_search_text,
    get_alias,
    known_targets,
    load_catalog_defs,
    load_dataset_catalog,
    normalize_text,
    resolve_exercise_muscle_group,
    secondary_muscle_groups,
)
from .seed import seed_catalog, seed_dataset, seed_reference
from .sync import (
    apply_sync_training,
    apply_training_sync,
    get_full_sync_state,
    get_sync_state,
    get_training_sync_state,
    merge_notes,
    sync_training,
    training_sync_state,
    validate_sync_shape,
)
from .timeutil import (
    date_key_in_timezone,
    is_date_key,
    shift_date_key,
    start_of_week_key,
    today_key,
    valid_timezone,
    week_range,
)
from .utils import deterministic_id, now_ms, user_id_of
from .workouts import (
    append_sets,
    assemble_bundles,
    delete_set,
    get_context,
    get_exercise_history,
    get_or_create_profile,
    get_personal_records,
    get_week_summary,
    get_workout,
    hard_delete_set,
    hard_delete_workout,
    list_workouts,
    log_workout,
    profile_snapshot,
    restore_profile_snapshot,
    restore_set,
    restore_workout,
    set_snapshot,
    soft_delete_workout,
    update_profile,
    update_set,
    update_workout,
    validate_reps,
    validate_set,
    validate_weight,
    workout_snapshot,
)


def delete_user_training_data(user_id) -> dict:
    """Remove every training row owned by the user (workouts, sets, catalog).

    Call from account deletion inside its outer transaction, or standalone.
    Returns deleted row counts for observability/tests.
    """
    uid = user_id_of(user_id)
    with transaction.atomic():
        sets_qs = WorkoutSet.objects.filter(workout__user_id=uid)
        entries_qs = WorkoutExercise.objects.filter(workout__user_id=uid)
        sets_deleted = sets_qs.count()
        entries_deleted = entries_qs.count()
        sets_qs.delete()
        entries_qs.delete()
        workouts_deleted = Workout.objects.filter(user_id=uid).count()
        Workout.objects.filter(user_id=uid).delete()

        aliases_qs = ExerciseAlias.objects.filter(
            Q(user_id=uid) | Q(exercise__owner_id=uid)
        )
        aliases_deleted = aliases_qs.count()
        aliases_qs.delete()
        secondary_qs = ExerciseSecondaryMuscleGroup.objects.filter(
            exercise__owner_id=uid
        )
        secondary_deleted = secondary_qs.count()
        secondary_qs.delete()
        exercises_deleted = Exercise.objects.filter(owner_id=uid).count()
        Exercise.objects.filter(owner_id=uid).delete()
        profiles_deleted = UserProfile.objects.filter(user_id=uid).count()
        UserProfile.objects.filter(user_id=uid).delete()
    return {
        "workouts": workouts_deleted,
        "workout_sets": sets_deleted,
        "workout_exercises": entries_deleted,
        "exercise_aliases": aliases_deleted,
        "exercise_secondary_muscles": secondary_deleted,
        "exercises": exercises_deleted,
        "profiles": profiles_deleted,
    }


cleanup_user_training = delete_user_training_data


__all__ = [
    # models
    "Equipment",
    "Exercise",
    "ExerciseAlias",
    "ExerciseCategory",
    "ExerciseSecondaryMuscleGroup",
    "ExerciseTarget",
    "MuscleGroup",
    "UserProfile",
    "Workout",
    "WorkoutExercise",
    "WorkoutSet",
    # normalization/time
    "build_search_text",
    "date_key_in_timezone",
    "deterministic_id",
    "get_alias",
    "is_date_key",
    "known_targets",
    "load_catalog_defs",
    "load_dataset_catalog",
    "normalize_text",
    "now_ms",
    "resolve_exercise_muscle_group",
    "secondary_muscle_groups",
    "shift_date_key",
    "start_of_week_key",
    "today_key",
    "user_id_of",
    "valid_timezone",
    "week_range",
    # seed
    "seed_catalog",
    "seed_dataset",
    "seed_reference",
    # catalog/exercises
    "Facets",
    "Resolved",
    "find_facet_by",
    "load_facets",
    "load_exercise_rows",
    "load_secondary_groups",
    "to_exercise_ref",
    "load_exercise_refs",
    "get_exercise_facets",
    "list_muscle_groups",
    "list_equipment_values",
    "list_exercise_categories",
    "search_exercises",
    "resolve_exercise",
    "get_exercise_card",
    # custom exercises
    "create_custom_exercise",
    "update_custom_exercise",
    "deactivate_custom_exercise",
    "undo_custom_exercise",
    "list_custom_exercises",
    "merge_custom_from_sync",
    "upsert_custom_exercise",
    # workouts/profile/snapshots
    "validate_weight",
    "validate_reps",
    "validate_set",
    "get_or_create_profile",
    "update_profile",
    "profile_snapshot",
    "restore_profile_snapshot",
    "assemble_bundles",
    "get_workout",
    "list_workouts",
    "get_exercise_history",
    "get_personal_records",
    "get_week_summary",
    "get_context",
    "log_workout",
    "append_sets",
    "update_set",
    "delete_set",
    "update_workout",
    "soft_delete_workout",
    "workout_snapshot",
    "set_snapshot",
    "restore_workout",
    "hard_delete_workout",
    "restore_set",
    "hard_delete_set",
    # sync/account cleanup
    "validate_sync_shape",
    "merge_notes",
    "apply_sync_training",
    "apply_training_sync",
    "sync_training",
    "get_sync_state",
    "get_training_sync_state",
    "training_sync_state",
    "get_full_sync_state",
    "delete_user_training_data",
    "cleanup_user_training",
]
