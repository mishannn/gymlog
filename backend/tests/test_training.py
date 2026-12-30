"""Tests for the training domain: catalog, custom exercises, workouts, sync."""

from __future__ import annotations

import json
import uuid

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from apps.accounts.models import User
from apps.common.errors import ToolError
from apps.training import services
from apps.training.models import (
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
from apps.training.normalization import (
    load_dataset_catalog,
    normalize_text,
    secondary_muscle_groups,
    resolve_exercise_muscle_group,
)
from apps.training.timeutil import (
    date_key_in_timezone,
    is_date_key,
    shift_date_key,
    start_of_week_key,
)
from apps.training.utils import deterministic_id, now_ms


FIXTURE_DATASET = [
    {
        "id": "0001",
        "name": "3/4 sit-up",
        "name_ru": "Скручивания 3/4",
        "category": "waist",
        "equipment": "body weight",
        "target": "abs",
        "muscle_group": "hip flexors",
        "secondary_muscles": ["hip flexors", "lower back"],
        "steps_ru": ["Лечь", "Подняться"],
        "image": "images/0001.jpg",
        "gif": "videos/0001.gif",
        "attribution": "test",
    },
    {
        "id": "0025",
        "name": "barbell bench press",
        "name_ru": "Жим штанги лёжа",
        "category": "chest",
        "equipment": "barbell",
        "target": "pectorals",
        "muscle_group": "pectorals",
        "secondary_muscles": ["triceps", "delts"],
        "steps_ru": ["Лечь", "Жать"],
        "image": "images/0025.jpg",
        "gif": "videos/0025.gif",
        "attribution": "test",
    },
    {
        "id": "0043",
        "name": "barbell full squat",
        "name_ru": "Приседания со штангой",
        "category": "upper legs",
        "equipment": "barbell",
        "target": "glutes",
        "muscle_group": "glutes",
        "secondary_muscles": ["quads", "hamstrings"],
        "steps_ru": ["Встать", "Присесть"],
        "image": "images/0043.jpg",
        "gif": "videos/0043.gif",
        "attribution": "test",
    },
    {
        "id": "0100",
        "name": "dumbbell bench press",
        "name_ru": "Жим гантелей лёжа",
        "category": "chest",
        "equipment": "dumbbell",
        "target": "pectorals",
        "muscle_group": "pectorals",
        "secondary_muscles": ["triceps", "delts"],
        "steps_ru": ["Лечь", "Жать"],
        "image": "images/0100.jpg",
        "gif": "videos/0100.gif",
        "attribution": "test",
    },
    {
        "id": "0200",
        "name": "barbell romanian deadlift",
        "name_ru": "Румынская тяга",
        "category": "upper legs",
        "equipment": "barbell",
        "target": "hamstrings",
        "muscle_group": "hamstrings",
        "secondary_muscles": ["glutes"],
        "steps_ru": ["Взять", "Тянуть"],
        "image": "images/0200.jpg",
        "gif": "videos/0200.gif",
        "attribution": "test",
    },
]


@pytest.fixture
def user_a(db):
    return User.objects.create_user(
        email="a@example.com", password="password12345", name="User A"
    )


@pytest.fixture
def user_b(db):
    return User.objects.create_user(
        email="b@example.com", password="password12345", name="User B"
    )


@pytest.fixture
def seeded(db):
    return services.seed_dataset(FIXTURE_DATASET)


def _uid(user) -> str:
    return str(user.pk)


def test_normalization_muscle_resolver_and_dates():
    assert normalize_text("  ЖИМ  Штанги — лёжа!  ") == "жим штанги лежа"
    assert normalize_text("Cable_Seated-Row (v-bar)") == "cable seated row v bar"

    base = {
        "name": "",
        "name_ru": "",
        "category": "upper legs",
        "target": "glutes",
        "secondary_muscles": [],
    }
    cases = [
        ("leg extension", "Разгибание ног", "upper legs", "quads", "quads"),
        (
            "barbell full squat",
            "Приседания со штангой",
            "upper legs",
            "glutes",
            "quads",
        ),
        ("barbell curl", "Подъём штанги на бицепс", "upper arms", "biceps", "biceps"),
        ("3/4 sit-up", "Скручивания 3/4", "waist", "abs", "core"),
    ]
    for name, name_ru, category, target, want in cases:
        ex = {
            **base,
            "name": name,
            "name_ru": name_ru,
            "category": category,
            "target": target,
        }
        assert resolve_exercise_muscle_group(ex) == want

    secondary = secondary_muscle_groups(
        {"target": "glutes", "secondary_muscles": ["quads", "hamstrings"]}, "quads"
    )
    assert secondary == ["glutes", "hamstrings"]

    instant = 1767268800000  # 2026-01-01T12:00:00Z
    assert date_key_in_timezone("Pacific/Kiritimati", instant) == "2026-01-02"
    assert date_key_in_timezone("America/Los_Angeles", instant) == "2026-01-01"
    assert shift_date_key("2026-12-01", -1) == "2026-11-30"
    assert start_of_week_key("2026-12-01") == "2026-11-30"
    assert start_of_week_key("2026-11-30") == "2026-11-30"
    assert is_date_key("2026-11-30")
    assert not is_date_key("2026-02-30")
    assert not is_date_key("30-11-2026")


@pytest.mark.django_db
def test_seed_full_catalog_idempotent_and_command(tmp_path):
    dataset = load_dataset_catalog()
    assert len(dataset) == 1324

    stats = services.seed_dataset(dataset, now=1000)
    assert stats["exercises"] == 1324
    assert stats["aliases"] == 27
    assert stats["chunks"] == 53
    assert stats["secondary"] > 0

    assert MuscleGroup.objects.count() == 11
    assert Equipment.objects.count() == 28
    assert ExerciseCategory.objects.count() == 10
    assert ExerciseTarget.objects.count() == 19
    assert Exercise.objects.count() == 1324
    assert ExerciseAlias.objects.filter(source="dataset").count() == stats["aliases"]
    assert ExerciseSecondaryMuscleGroup.objects.count() == stats["secondary"]

    bench = Exercise.objects.select_related(
        "primary_muscle_group", "equipment", "category", "target"
    ).get(id="ds-0025")
    assert bench.dataset_id == "0025"
    assert bench.name_en == "barbell bench press"
    assert bench.name_ru == "Жим штанги лёжа"
    assert bench.primary_muscle_group_id == "chest"
    assert bench.equipment_id == "barbell"
    assert bench.category_id == "chest"
    assert bench.target_id == "pectorals"
    assert "videos/0025" in bench.media_url and bench.media_url.endswith(".gif")
    assert bench.instructions_ru
    assert not bench.is_custom and bench.is_active
    assert bench.is_custom is False
    assert "жим штанги лежа" in bench.search_text
    assert ExerciseAlias.objects.filter(
        id="dsa-0025-ru", exercise_id="ds-0025", locale="ru", source="dataset"
    ).exists()

    first_ids = set(
        ExerciseSecondaryMuscleGroup.objects.filter(exercise_id="ds-0043").values_list(
            "muscle_group_id", flat=True
        )
    )
    assert first_ids

    # Search/resolve/card semantics hold on the full 1324-exercise catalog.
    probe = "full-catalog-probe"
    quad_search = services.search_exercises(
        probe, {"muscle_group": "quads", "equipment": "barbell", "limit": 50}
    )
    assert "ds-0043" in [item["id"] for item in quad_search["items"]]
    assert services.resolve_exercise(probe, "Жим штанг лежа").row.id == "ds-0025"
    card = services.get_exercise_card(probe, "Жим штанги лёжа")
    assert card["id"] == "ds-0025"
    assert "videos/0025" in card["media_url"]
    with pytest.raises(ToolError) as exc:
        services.resolve_exercise(probe, "Жим")
    assert exc.value.code == "AMBIGUOUS_EXERCISE"

    # Re-running refreshes updated_at but keeps created_at and row counts.
    stats_again = services.seed_dataset(dataset, now=2000)
    assert stats_again == stats
    assert Exercise.objects.count() == 1324
    assert ExerciseSecondaryMuscleGroup.objects.count() == stats["secondary"]
    assert ExerciseAlias.objects.filter(source="dataset").count() == stats["aliases"]
    bench.refresh_from_db()
    assert bench.created_at == 1000
    assert bench.updated_at == 2000
    again_ids = set(
        ExerciseSecondaryMuscleGroup.objects.filter(exercise_id="ds-0043").values_list(
            "muscle_group_id", flat=True
        )
    )
    assert again_ids == first_ids

    # Management command works with a dataset file and rejects tiny catalogs unless allowed.
    path = tmp_path / "exercises.json"
    path.write_text(json.dumps(FIXTURE_DATASET), encoding="utf-8")
    from io import StringIO

    out = StringIO()
    call_command(
        "seed_training",
        dataset=str(path),
        allow_small=True,
        stdout=out,
    )
    assert "Seeded 5 exercises" in out.getvalue()


@pytest.mark.django_db
def test_exercise_facets_search_resolve_and_card(user_a, seeded):
    uid = _uid(user_a)
    facets = services.get_exercise_facets(uid)
    assert len(facets["muscle_groups"]) == 11
    assert len(facets["equipment"]) == 28
    assert len(facets["categories"]) == 10
    assert len(facets["targets"]) == 19

    groups = services.list_muscle_groups(uid, include_counts=True)
    assert len(groups) == 11
    assert "exercise_count" in groups[0]
    chest = next(item for item in groups if item["id"] == "chest")
    assert chest["exercise_count"] == 2
    free_weights = services.list_equipment_values("free_weight")
    assert free_weights and all(item["kind"] == "free_weight" for item in free_weights)
    assert len(services.list_exercise_categories()) == 10

    by_id = services.search_exercises(
        uid, {"muscle_group": "quads", "equipment": "barbell"}
    )
    by_label = services.search_exercises(
        uid, {"muscle_group": "Квадрицепсы", "equipment": "Штанга"}
    )
    ids_id = [item["id"] for item in by_id["items"]]
    ids_label = [item["id"] for item in by_label["items"]]
    assert ids_id == ids_label
    assert "ds-0043" in ids_id

    sec = services.search_exercises(
        uid, {"query": "жим", "include_secondary": True, "limit": 5}
    )
    assert sec["ok"] and sec["count"] >= 2
    assert sec["filters"]["include_secondary"] is True
    names = [item["name_ru"] for item in sec["items"]]
    assert "Жим штанги лёжа" in names
    assert sec["items"][0]["match"] in ("exact", "alias", "prefix")

    with pytest.raises(ToolError) as exc:
        services.search_exercises(uid, {})
    assert exc.value.code == "EMPTY_QUERY"
    with pytest.raises(ToolError) as exc:
        services.search_exercises(uid, {"muscle_group": "nope"})
    assert exc.value.code == "UNKNOWN_FACET"

    resolved = services.resolve_exercise(uid, "Жим штанги лёжа")
    assert resolved.row.id == "ds-0025"
    assert resolved.ref["id"] == "ds-0025"
    assert resolved.match == "alias"
    assert services.resolve_exercise(uid, "ds-0025").match == "id"

    typo = services.resolve_exercise(uid, "Жим штанг лежа")
    assert typo.row.id == "ds-0025"
    assert typo.match == "fuzzy"

    with pytest.raises(ToolError) as exc:
        services.resolve_exercise(uid, "Жим")
    assert exc.value.code == "AMBIGUOUS_EXERCISE"
    assert len(exc.value.candidates) >= 2

    card = services.get_exercise_card(uid, "Жим штанги лёжа")
    assert card["id"] == "ds-0025"
    assert card["media_url"].endswith("videos/0025.gif")
    assert card["instructions_ru"] == ["Лечь", "Жать"]
    assert any(
        alias["alias"] == "Жим штанги лёжа" and alias["locale"] == "ru"
        for alias in card["aliases"]
    )
    assert card["pr"] == 0
    assert card["usage_count"] == 0
    assert card["last_used"] is None
    assert card["secondary_muscle_groups"]


@pytest.mark.django_db
def test_custom_exercise_ownership_aliases_update_and_undo(user_a, user_b, seeded):
    a = _uid(user_a)
    b = _uid(user_b)

    created = services.create_custom_exercise(
        a,
        {
            "name": "My Press",
            "nameRu": "Мой жим",
            "muscleGroup": "Грудь",
            "equipment": "Штанга",
            "category": "chest",
            "target": "pectorals",
            "instructions": ["step one"],
        },
    )
    custom_id = created["id"]
    uuid.UUID(custom_id)
    row = Exercise.objects.get(id=custom_id)
    assert row.is_custom and row.is_active
    assert row.owner_id == a
    assert row.name_en == "My Press"
    assert row.name_ru == "Мой жим"
    assert row.primary_muscle_group_id == "chest"
    assert row.equipment_id == "barbell"
    assert row.category_id == "chest"
    assert row.target_id == "pectorals"
    assert row.instructions_ru == ["step one"]
    assert "мой жим" in row.search_text
    aliases = list(
        ExerciseAlias.objects.filter(exercise_id=custom_id).values_list(
            "alias", "locale", "source", "user_id"
        )
    )
    assert ("Мой жим", "ru", "user", a) in aliases

    assert services.resolve_exercise(a, custom_id).row.id == custom_id
    assert services.search_exercises(a, {"query": "мой жим"})["count"] == 1
    with pytest.raises(ToolError) as exc:
        services.resolve_exercise(b, custom_id)
    assert exc.value.code == "NOT_FOUND"
    with pytest.raises(ToolError):
        services.update_custom_exercise(a, custom_id, {"name": ""})

    # Foreign user cannot modify/deactivate/undo.
    with pytest.raises(ToolError) as exc:
        services.update_custom_exercise(b, custom_id, {"name": "Hacked"})
    assert exc.value.code == "NOT_FOUND"
    assert services.deactivate_custom_exercise(b, custom_id) is False
    services.undo_custom_exercise(b, custom_id)
    assert Exercise.objects.get(id=custom_id).is_active

    card = services.get_exercise_card(a, custom_id)
    assert card["name_en"] == "My Press"
    assert card["instructions_ru"] == ["step one"]

    updated = services.update_custom_exercise(
        a,
        custom_id,
        {
            "name": "My Press 2",
            "nameRu": "Мой жим 2",
            "equipment": "Гантели",
            "instructions": ["new step"],
        },
    )
    assert updated["ref"]["name_en"] == "My Press 2"
    row.refresh_from_db()
    assert row.equipment_id == "dumbbell"
    assert row.instructions_ru == ["new step"]
    assert row.updated_at >= 1
    # Existing alias remains searchable after rename.
    assert services.resolve_exercise(a, "Мой жим").row.id == custom_id
    assert services.resolve_exercise(a, "Мой жим 2").row.id == custom_id

    assert services.deactivate_custom_exercise(a, custom_id) is True
    assert services.deactivate_custom_exercise(a, custom_id) is False
    row.refresh_from_db()
    assert row.is_active is False
    assert services.list_custom_exercises(a)[0].id == custom_id
    with pytest.raises(ToolError) as exc:
        services.resolve_exercise(a, custom_id)
    assert exc.value.code == "NOT_FOUND"

    # Unused custom exercise undo hard-deletes it and its aliases.
    unused = services.create_custom_exercise(
        a,
        {
            "name": "Unused",
            "nameRu": "Неиспользуемый",
            "muscleGroup": "Спина",
            "equipment": "Свой вес",
        },
    )
    assert ExerciseAlias.objects.filter(exercise_id=unused["id"]).exists()
    services.undo_custom_exercise(a, unused["id"])
    assert not Exercise.objects.filter(id=unused["id"]).exists()
    assert not ExerciseAlias.objects.filter(exercise_id=unused["id"]).exists()

    # Used custom exercise undo deactivates instead of deleting.
    used = services.create_custom_exercise(
        a,
        {
            "name": "Used Press",
            "nameRu": "Используемый жим",
            "muscleGroup": "Грудь",
            "equipment": "Штанга",
        },
    )
    logged = services.log_workout(
        a,
        {
            "date": "2026-12-01",
            "exercises": [
                {"exercise": used["id"], "sets": [{"weight": 40, "reps": 8}]}
            ],
        },
    )
    assert logged["ok"]
    services.undo_custom_exercise(a, used["id"])
    assert Exercise.objects.filter(id=used["id"], is_active=False).exists()


@pytest.mark.django_db
def test_custom_sync_merge_remap_lww_and_upsert(user_a, user_b, seeded):
    a = _uid(user_a)
    b = _uid(user_b)

    def custom_body(ex_id, name, name_ru, updated_at, steps):
        return {
            "id": ex_id,
            "name": name,
            "nameRu": name_ru,
            "category": "chest",
            "equipment": "barbell",
            "target": "pectorals",
            "muscleGroup": "chest",
            "secondaryMuscles": [],
            "instructionStepsRu": steps,
            "isActive": True,
            "createdAt": 1,
            "updatedAt": updated_at,
        }

    remap = services.merge_custom_from_sync(
        a, [custom_body("custom-1", "My Press", "Мой жим", 1, ["step"])]
    )
    assert remap == {}
    row = Exercise.objects.get(id="custom-1")
    assert row.owner_id == a and row.instructions_ru == ["step"]
    assert ExerciseAlias.objects.filter(exercise_id="custom-1", user_id=a).exists()

    # Newer update applies in place; older/equal is skipped (LWW).
    services.merge_custom_from_sync(
        a, [custom_body("custom-1", "My Press", "Мой жим", 2, ["new step"])]
    )
    row.refresh_from_db()
    assert row.instructions_ru == ["new step"]
    assert row.updated_at == 2
    services.merge_custom_from_sync(
        a, [custom_body("custom-1", "My Press", "Мой жим", 1, ["old step"])]
    )
    row.refresh_from_db()
    assert row.instructions_ru == ["new step"]
    assert row.updated_at == 2

    # Rename conflict: same id, different normalized name => deterministic new id.
    remap = services.merge_custom_from_sync(
        a, [custom_body("custom-1", "Other Press", "Другой жим", 2, ["step"])]
    )
    expected = deterministic_id("exercise", a, "custom-1", normalize_text("Другой жим"))
    assert remap == {"custom-1": expected}
    assert Exercise.objects.filter(id="custom-1", name_ru="Мой жим").exists()
    new_row = Exercise.objects.get(id=expected)
    assert new_row.owner_id == a
    assert new_row.name_en == "Other Press"
    assert new_row.is_custom

    # Dataset exercise id cannot be hijacked; owned copy gets deterministic remap.
    remap = services.merge_custom_from_sync(
        a,
        [
            custom_body(
                "ds-0025",
                "Жим штанги лёжа",
                "Жим штанги лёжа",
                5,
                ["my step"],
            )
        ],
    )
    target = deterministic_id(
        "exercise", a, "ds-0025", normalize_text("Жим штанги лёжа")
    )
    assert remap == {"ds-0025": target}
    assert Exercise.objects.get(id="ds-0025").owner_id is None
    assert Exercise.objects.get(id="ds-0025").is_custom is False
    assert Exercise.objects.get(id=target).owner_id == a

    # Foreign-owned id collision creates a deterministic owned copy; foreign row intact.
    services.merge_custom_from_sync(
        b, [custom_body("shared-id", "B Press", "Б жим", 1, ["b"])]
    )
    result = services.upsert_custom_exercise(
        a, custom_body("shared-id", "A Press", "А жим", 1, ["a"])
    )
    expected_a = deterministic_id("exercise", a, "shared-id", normalize_text("А жим"))
    assert result["id"] == expected_a
    assert result["remapped_from"] == "shared-id"
    assert result["remap"] == {"shared-id": expected_a}
    assert result["action"] == "created"
    assert Exercise.objects.get(id="shared-id").owner_id == b
    assert Exercise.objects.get(id="shared-id").name_en == "B Press"
    assert result["row"].id == expected_a

    # isActive=false is persisted and returned in state.
    inactive = custom_body("custom-inactive", "Old Press", "Старый жим", 1, [])
    inactive["isActive"] = False
    services.merge_custom_from_sync(a, [inactive])
    state = services.get_sync_state(a)
    inactive_value = next(
        item for item in state["customExercises"] if item["id"] == "custom-inactive"
    )
    assert inactive_value["isActive"] is False
    assert inactive_value["source"] == "custom"


@pytest.mark.django_db
def test_workout_lifecycle_history_summary_profile_and_snapshots(
    user_a, user_b, seeded
):
    a = _uid(user_a)
    b = _uid(user_b)

    first = services.log_workout(
        a,
        {
            "date": "2026-11-30",
            "note": "first",
            "exercises": [
                {
                    "exercise": "Жим штанги лёжа",
                    "sets": [
                        {"weight": 80, "reps": 5},
                        {"weight": 80, "reps": 5},
                    ],
                }
            ],
        },
    )
    assert first["ok"] is True
    assert first["duplicate"] is False
    assert first["resolved_date"] == "2026-11-30"
    workout_id = first["workout"]["workout"]["id"]
    uuid.UUID(workout_id)
    assert first["workout"]["workout"]["source"] == "mcp"
    assert first["workout"]["workout"]["createdAt"] > 1_000_000_000_000
    assert first["workout"]["exercises"][0]["volume"] == 800
    assert len(first["workout"]["exercises"][0]["sets"]) == 2
    assert first["exercises"][0]["id"] == "ds-0025"

    # Default date uses profile timezone; validation errors.
    today_result = services.log_workout(
        a,
        {"exercises": [{"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}]},
    )
    assert is_date_key(today_result["resolved_date"])
    with pytest.raises(ToolError) as exc:
        services.log_workout(a, {"date": "2026-02-30", "exercises": []})
    assert exc.value.code == "INVALID_INPUT"
    with pytest.raises(ToolError) as exc:
        services.log_workout(a, {"date": "2026-12-01", "exercises": []})
    assert exc.value.code == "INVALID_INPUT"
    with pytest.raises(ToolError) as exc:
        services.log_workout(
            a,
            {
                "date": "2026-12-01",
                "exercises": [
                    {"exercise": "ds-0025", "sets": [{"weight": 501, "reps": 5}]}
                ],
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    with pytest.raises(ToolError) as exc:
        services.log_workout(
            a,
            {
                "date": "2026-12-01",
                "exercises": [
                    {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 0}]}
                ],
            },
        )
    assert exc.value.code == "INVALID_INPUT"

    got = services.get_workout(a, {"id": workout_id})
    assert got["workout"]["id"] == workout_id
    by_date = services.get_workout(a, {"date": "2026-11-30"})
    assert by_date["workout"]["id"] == workout_id
    with pytest.raises(ToolError) as exc:
        services.get_workout(a, {"date": "2026-13-01"})
    assert exc.value.code == "INVALID_INPUT"

    # Ownership isolation.
    with pytest.raises(ToolError) as exc:
        services.get_workout(b, {"id": workout_id})
    assert exc.value.code == "WORKOUT_NOT_FOUND"
    with pytest.raises(ToolError) as exc:
        services.soft_delete_workout(b, workout_id)
    assert exc.value.code == "WORKOUT_NOT_FOUND"
    b_history = services.get_exercise_history(b, "ds-0025")
    assert b_history["stats"]["total_sets"] == 0
    assert b_history["stats"]["pr"] == 0

    listed = services.list_workouts(
        a, {"from": "2026-11-30", "to": "2026-11-30", "limit": 10}
    )
    assert listed["ok"] and len(listed["items"]) == 1
    assert listed["items"][0]["set_count"] == 2
    assert listed["items"][0]["volume"] == 800
    assert listed["items"][0]["exercises"][0]["id"] == "ds-0025"
    with pytest.raises(ToolError) as exc:
        services.list_workouts(a, {"from": "bad-date"})
    assert exc.value.code == "INVALID_INPUT"

    appended = services.append_sets(
        a,
        {
            "workout_id": workout_id,
            "exercise": "ds-0025",
            "sets": [
                {"weight": 65, "reps": 5},
                {"weight": 70, "reps": 5},
            ],
        },
    )
    assert appended["ok"]
    sets_after_append = appended["workout"]["exercises"][0]["sets"]
    assert [item["position"] for item in sets_after_append] == [1, 2, 3, 4]

    first_set_id = sets_after_append[0]["id"]
    updated = services.update_set(
        a, {"set_id": sets_after_append[2]["id"], "weight": 67.5, "reps": 6}
    )
    assert updated["ok"]
    assert updated["set"]["weight"] == 67.5
    assert updated["set"]["reps"] == 6
    assert updated["before"] == {"weight": 65, "reps": 5}
    with pytest.raises(ToolError) as exc:
        services.update_set(a, {"set_id": updated["set"]["id"]})
    assert exc.value.code == "INVALID_INPUT"
    with pytest.raises(ToolError) as exc:
        services.update_set(b, {"set_id": updated["set"]["id"], "weight": 1})
    assert exc.value.code == "SET_NOT_FOUND"

    before_delete_snapshot = services.set_snapshot(a, first_set_id)
    deleted = services.delete_set(a, first_set_id)
    assert deleted["ok"] and deleted["deleted_set_id"] == first_set_id
    assert deleted["exercise"]["id"] == "ds-0025"
    after_delete_snapshot = services.set_snapshot(a, first_set_id)
    assert after_delete_snapshot["set"]["deletedAt"] == deleted["deleted_at"]
    with pytest.raises(ToolError) as exc:
        services.delete_set(b, first_set_id)
    assert exc.value.code == "SET_NOT_FOUND"

    got_after = services.get_workout(a, {"id": workout_id})
    remaining_sets = got_after["exercises"][0]["sets"]
    assert len(remaining_sets) == 3
    # 80*5 (second original) + 67.5*6 + 70*5 = 400 + 405 + 350 = 1155
    summary = services.get_week_summary(
        a, {"from": "2026-11-30", "to": "2026-12-01"}
    )
    assert summary["workouts"] == 1
    assert summary["sets"] == 3
    assert summary["volume"] == 1155
    assert summary["by_muscle_group"][0]["id"] == "chest"
    assert summary["by_muscle_group"][0]["label_ru"] == "Грудь"
    assert summary["by_equipment"][0]["id"] == "barbell"
    assert summary["by_equipment"][0]["volume"] == 1155

    history = services.get_exercise_history(a, "Жим штанги лёжа", limit=5)
    assert history["ok"]
    assert history["exercise"]["id"] == "ds-0025"
    assert len(history["sessions"]) >= 1
    session_1130 = next(
        item for item in history["sessions"] if item["date"] == "2026-11-30"
    )
    assert session_1130["top_set"] == {"weight": 80, "reps": 5}
    assert len(session_1130["sets"]) == 3
    assert history["stats"]["pr"] == 80
    assert history["stats"]["pr_reps"] == 6
    assert history["stats"]["e1rm"] > 90
    assert history["stats"]["total_sets"] == 4  # includes both workouts (today one too)
    assert history["stats"]["total_workouts"] == 2

    records = services.get_personal_records(a, "ds-0025")
    assert records["stats"]["pr"] == 80
    assert records["stats"]["total_sets"] == 4
    assert records["stats"]["total_workouts"] == 2
    assert records["stats"]["last_used"] == today_result["resolved_date"]

    card = services.get_exercise_card(a, "Жим штанги лёжа")
    assert card["pr"] == 80
    assert card["pr_reps"] == 6
    assert card["usage_count"] == 4
    assert card["last_used"] == today_result["resolved_date"]

    # Profile defaults, update, validation, snapshot/restore.
    profile = services.get_or_create_profile(a)
    assert profile["timezone"] == "Europe/Moscow"
    assert profile["daysPerWeek"] == 4
    assert profile["focusGroups"] == []
    ctx = services.get_context(a)
    assert ctx["ok"] and ctx["profile"]["timezone"] == "Europe/Moscow"
    assert ctx["week"]["workouts"] >= 1
    assert ctx["last_workout"] is not None

    snapshot = services.profile_snapshot(a)
    updated_profile = services.update_profile(
        a,
        {
            "experience": "advanced",
            "mode": "maintain",
            "days_per_week": 5,
            "focus_groups": ["chest", "back"],
            "timezone": "UTC",
        },
    )
    assert updated_profile["experience"] == "advanced"
    assert updated_profile["mode"] == "maintain"
    assert updated_profile["daysPerWeek"] == 5
    assert updated_profile["focusGroups"] == ["chest", "back"]
    assert updated_profile["timezone"] == "UTC"
    ctx2 = services.get_context(a)
    assert ctx2["profile"]["timezone"] == "UTC"
    assert ctx2["profile"]["days_per_week"] == 5
    assert len(ctx2["profile"]["focus_groups"]) == 2

    for bad in (
        {"days_per_week": 9},
        {"days_per_week": 2.5},
        {"focus_groups": ["chest", "back", "quads", "glutes"]},
        {"focus_groups": ["nope"]},
        {"timezone": "Not/A_Zone"},
        {"experience": "pro"},
        {"mode": "cut"},
    ):
        with pytest.raises(ToolError) as exc:
            services.update_profile(a, bad)
        assert exc.value.code == "INVALID_INPUT"

    services.restore_profile_snapshot(a, snapshot["profile"])
    restored_profile = services.get_or_create_profile(a)
    assert restored_profile["experience"] == "intermediate"
    assert restored_profile["mode"] == "growth"
    assert restored_profile["daysPerWeek"] == 4
    assert restored_profile["focusGroups"] == []
    assert restored_profile["timezone"] == "Europe/Moscow"
    assert restored_profile["createdAt"] == snapshot["profile"]["createdAt"]
    assert restored_profile["updatedAt"] == snapshot["profile"]["updatedAt"]

    # Workout snapshots/soft delete/restore/hard delete.
    full_snapshot = services.workout_snapshot(a, workout_id)
    assert full_snapshot["workout"]["id"] == workout_id
    assert len(full_snapshot["exercises"][0]["sets"]) == 4  # includes deleted set

    soft_deleted = services.soft_delete_workout(a, workout_id)
    assert soft_deleted["deleted_at"] > 0
    with pytest.raises(ToolError) as exc:
        services.get_workout(a, {"id": workout_id})
    assert exc.value.code == "WORKOUT_NOT_FOUND"
    assert services.workout_snapshot(a, workout_id)["workout"]["deletedAt"] is not None

    services.restore_workout(a, full_snapshot)
    restored = services.get_workout(a, {"id": workout_id})
    assert restored["workout"]["deletedAt"] is None
    assert len(restored["exercises"][0]["sets"]) == 3
    assert restored["workout"]["note"] == "first"

    services.restore_set(before_delete_snapshot)
    restored_set = services.set_snapshot(a, first_set_id)
    assert restored_set["set"]["deletedAt"] is None
    assert restored_set["set"]["weight"] == 80

    edited = services.update_workout(
        a,
        workout_id,
        {
            "date": "2026-12-01",
            "start_time": "10:00",
            "end_time": "11:00",
            "note": "edited",
        },
    )
    assert edited["workout"]["date"] == "2026-12-01"
    assert edited["workout"]["startTime"] == "10:00"
    assert edited["workout"]["endTime"] == "11:00"
    assert edited["workout"]["note"] == "edited"
    with pytest.raises(ToolError) as exc:
        services.update_workout(b, workout_id, {"note": "foreign"})
    assert exc.value.code == "WORKOUT_NOT_FOUND"
    with pytest.raises(ToolError) as exc:
        services.update_workout(a, workout_id, {"date": "bad"})
    assert exc.value.code == "INVALID_INPUT"

    services.hard_delete_set(restored_set["set"]["id"])
    assert services.set_snapshot(a, first_set_id) is None
    services.hard_delete_workout(a, workout_id)
    assert services.workout_snapshot(a, workout_id) is None
    assert not Workout.objects.filter(id=workout_id).exists()
    assert not WorkoutSet.objects.filter(workout_id=workout_id).exists()


@pytest.mark.django_db
def test_sync_workouts_lww_tombstones_ownership_and_custom_remap(
    user_a, user_b, seeded
):
    a = _uid(user_a)
    b = _uid(user_b)

    assert services.merge_notes(None, "new") == "new"
    assert services.merge_notes("old", None) == "old"
    assert services.merge_notes("bench 80", "bench 80 x5") == "bench 80 x5"
    assert services.merge_notes("a", "b") == "a\n\n---\n\nb"
    assert services.merge_notes("", "") is None

    with pytest.raises(ToolError) as exc:
        services.validate_sync_shape({})
    assert exc.value.code == "INVALID_INPUT"

    wid = str(uuid.uuid4())
    s1 = wid + "-s1"
    s2 = wid + "-s2"

    def push(user_id, body):
        return services.sync_training(user_id, body)

    state = push(
        a,
        {
            "workouts": [
                {
                    "workout": {
                        "id": wid,
                        "date": "2026-11-23",
                        "note": "first",
                        "createdAt": 10,
                        "updatedAt": 1_000_000_000_000,
                    },
                    "exercises": [
                        {
                            "id": wid + "-entry",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [
                                {
                                    "id": s1,
                                    "position": 1,
                                    "weight": 70,
                                    "reps": 5,
                                    "createdAt": 10,
                                    "updatedAt": 10,
                                },
                                {
                                    "id": s2,
                                    "position": 2,
                                    "weight": 70,
                                    "reps": 5,
                                    "createdAt": 10,
                                    "updatedAt": 10,
                                },
                            ],
                        }
                    ],
                }
            ]
        },
    )
    workout_bundle = next(w for w in state["workouts"] if w["workout"]["id"] == wid)
    assert workout_bundle["workout"]["date"] == "2026-11-23"
    assert workout_bundle["workout"]["source"] == "web"
    assert workout_bundle["exercises"][0]["exerciseId"] == "ds-0025"
    assert len(workout_bundle["exercises"][0]["sets"]) == 2

    # Notes merge once; repeated push does not duplicate separator.
    state = push(
        a,
        {
            "workouts": [
                {
                    "workout": {
                        "id": wid,
                        "date": "2026-11-23",
                        "note": "second",
                        "createdAt": 10,
                        "updatedAt": 1_000_000_000_001,
                    },
                    "exercises": [],
                }
            ]
        },
    )
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    note = w["workout"]["note"]
    assert note.count("---") == 1 and "first" in note and "second" in note
    state = push(
        a,
        {
            "workouts": [
                {
                    "workout": {
                        "id": wid,
                        "date": "2026-11-23",
                        "note": "second",
                        "createdAt": 10,
                        "updatedAt": 1_000_000_000_001,
                    },
                    "exercises": [],
                }
            ]
        },
    )
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert w["workout"]["note"].count("---") == 1

    # Tombstones: deleting a set is stable on repeat and blocks stale updates.
    state = push(a, {"workouts": [], "deletedSetIds": [s1]})
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    deleted_set = next(
        item for item in w["exercises"][0]["sets"] if item["id"] == s1
    )
    assert deleted_set["deletedAt"] is not None
    deleted_at = deleted_set["deletedAt"]
    state = push(a, {"workouts": [], "deletedSetIds": [s1]})
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert (
        next(item for item in w["exercises"][0]["sets"] if item["id"] == s1)[
            "deletedAt"
        ]
        == deleted_at
    )

    state = push(
        a,
        {
            "workouts": [
                {
                    "workout": {
                        "id": wid,
                        "date": "2026-11-24",
                        "createdAt": 10,
                        "updatedAt": 5,  # stale relative to 1e12
                    },
                    "exercises": [
                        {
                            "id": wid + "-entry",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [
                                {
                                    "id": s1,
                                    "position": 1,
                                    "weight": 99,
                                    "reps": 5,
                                    "createdAt": 10,
                                    "updatedAt": 30,
                                },
                                {
                                    "id": s2,
                                    "position": 2,
                                    "weight": 70,
                                    "reps": 5,
                                    "createdAt": 10,
                                    "updatedAt": 10,
                                },
                            ],
                        }
                    ],
                }
            ]
        },
    )
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert w["workout"]["date"] == "2026-11-23"
    sets_map = {item["id"]: item for item in w["exercises"][0]["sets"]}
    assert sets_map[s1]["deletedAt"] is not None
    assert sets_map[s1]["weight"] == 70

    # Editing live set: older updatedAt ignored, newer applies.
    base_set_body = {
        "workouts": [
            {
                "workout": {
                    "id": wid,
                    "date": "2026-11-23",
                    "createdAt": 10,
                    "updatedAt": 1_000_000_000_002,
                },
                "exercises": [
                    {
                        "id": wid + "-entry",
                        "exerciseId": "ds-0025",
                        "position": 1,
                        "sets": [
                            {
                                "id": s2,
                                "position": 2,
                                "weight": 80,
                                "reps": 5,
                                "createdAt": 10,
                                "updatedAt": 5,
                            }
                        ],
                    }
                ],
            }
        ]
    }
    state = push(a, base_set_body)
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert next(item for item in w["exercises"][0]["sets"] if item["id"] == s2)[
        "weight"
    ] == 70
    base_set_body["workouts"][0]["exercises"][0]["sets"][0]["weight"] = 85.5
    base_set_body["workouts"][0]["exercises"][0]["sets"][0]["updatedAt"] = 20
    state = push(a, base_set_body)
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert next(item for item in w["exercises"][0]["sets"] if item["id"] == s2)[
        "weight"
    ] == 85.5

    # Workout deletion tombstone ignores stale/newer incoming bundles.
    state = push(a, {"workouts": [], "deletedWorkoutIds": [wid]})
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert w["workout"]["deletedAt"] is not None
    state = push(
        a,
        {
            "workouts": [
                {
                    "workout": {
                        "id": wid,
                        "date": "2026-11-25",
                        "createdAt": 10,
                        "updatedAt": 99_999_999_999_999,
                    },
                    "exercises": [],
                }
            ]
        },
    )
    w = next(item for item in state["workouts"] if item["workout"]["id"] == wid)
    assert w["workout"]["deletedAt"] is not None
    assert w["workout"]["date"] == "2026-11-23"

    # Unknown exercise, duplicate sets, duplicate exercises/workouts validation.
    with pytest.raises(ToolError) as exc:
        push(
            a,
            {
                "workouts": [
                    {
                        "workout": {
                            "id": str(uuid.uuid4()),
                            "date": "2026-11-20",
                        },
                        "exercises": [
                            {
                                "exerciseId": "not-an-exercise",
                                "sets": [
                                    {
                                        "id": "unknown-set-" + str(uuid.uuid4()),
                                        "weight": 10,
                                        "reps": 5,
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert "Unknown exercises" in exc.value.message

    with pytest.raises(ToolError) as exc:
        push(
            a,
            {
                "workouts": [
                    {
                        "workout": {"id": str(uuid.uuid4()), "date": "2026-11-20"},
                        "exercises": [
                            {
                                "exerciseId": "ds-0025",
                                "sets": [
                                    {"id": "dup-set", "weight": 10, "reps": 5},
                                    {"id": "dup-set", "weight": 10, "reps": 5},
                                ],
                            }
                        ],
                    }
                ]
            },
        )
    assert "appears twice" in exc.value.message

    with pytest.raises(ToolError) as exc:
        push(
            a,
            {
                "workouts": [
                    {
                        "workout": {"id": str(uuid.uuid4()), "date": "2026-11-20"},
                        "exercises": [
                            {
                                "exerciseId": "ds-0025",
                                "sets": [],
                            },
                            {
                                "exerciseId": "ds-0025",
                                "sets": [],
                            },
                        ],
                    }
                ]
            },
        )
    assert "appears twice" in exc.value.message

    dup_wid = str(uuid.uuid4())
    dup_bundle = {
        "workout": {"id": dup_wid, "date": "2026-11-20"},
        "exercises": [],
    }
    with pytest.raises(ToolError) as exc:
        push(a, {"workouts": [dup_bundle, dup_bundle]})
    assert "appears twice" in exc.value.message

    # Foreign ids cannot be touched.
    foreign_wid = str(uuid.uuid4())
    foreign_set = foreign_wid + "-set"
    push(
        a,
        {
            "workouts": [
                {
                    "workout": {
                        "id": foreign_wid,
                        "date": "2026-11-20",
                        "createdAt": 1,
                        "updatedAt": 1,
                    },
                    "exercises": [
                        {
                            "id": "a-entry",
                            "exerciseId": "ds-0025",
                            "sets": [
                                {
                                    "id": foreign_set,
                                    "weight": 60,
                                    "reps": 5,
                                    "position": 1,
                                }
                            ],
                        }
                    ],
                }
            ]
        },
    )
    with pytest.raises(ToolError) as exc:
        push(
            b,
            {
                "workouts": [
                    {
                        "workout": {
                            "id": foreign_wid,
                            "date": "2026-11-20",
                            "createdAt": 1,
                            "updatedAt": 1,
                        },
                        "exercises": [],
                    }
                ]
            },
        )
    assert exc.value.code == "WORKOUT_ID_CONFLICT"
    with pytest.raises(ToolError) as exc:
        push(b, {"workouts": [], "deletedWorkoutIds": [foreign_wid]})
    assert exc.value.code == "WORKOUT_ID_CONFLICT"
    with pytest.raises(ToolError) as exc:
        push(b, {"workouts": [], "deletedSetIds": [foreign_set]})
    assert exc.value.code == "SET_ID_CONFLICT"

    # Custom exercise sync + deactivate via deletedExerciseIds; foreign untouched.
    custom = {
        "id": "custom-sync-1",
        "name": "My Press",
        "nameRu": "Мой жим",
        "category": "chest",
        "equipment": "barbell",
        "target": "pectorals",
        "muscleGroup": "chest",
        "secondaryMuscles": ["triceps"],
        "instructionStepsRu": ["step"],
        "isActive": True,
        "createdAt": 1,
        "updatedAt": 1,
    }
    state = push(a, {"workouts": [], "customExercises": [custom]})
    custom_out = next(
        item for item in state["customExercises"] if item["id"] == "custom-sync-1"
    )
    assert custom_out["name"] == "My Press"
    assert custom_out["exerciseRef"]["id"] == "custom-sync-1"
    assert "triceps" in custom_out["secondaryMuscles"]
    assert custom_out["instructionStepsRu"] == ["step"]

    state = push(a, {"workouts": [], "deletedExerciseIds": ["custom-sync-1"]})
    custom_out = next(
        item for item in state["customExercises"] if item["id"] == "custom-sync-1"
    )
    assert custom_out["isActive"] is False

    # Foreign user's deactivate does not affect A's exercise.
    push(b, {"workouts": [], "deletedExerciseIds": ["custom-sync-1"]})
    assert Exercise.objects.get(id="custom-sync-1").is_active is False

    # Rename collision remaps workout references inside the same payload.
    state = push(
        a,
        {
            "customExercises": [
                {
                    **custom,
                    "name": "Renamed Press",
                    "nameRu": "Переименованный жим",
                    "updatedAt": 2,
                }
            ],
            "workouts": [
                {
                    "workout": {
                        "id": str(uuid.uuid4()),
                        "date": "2026-12-02",
                        "createdAt": 2,
                        "updatedAt": 2,
                    },
                    "exercises": [
                        {
                            "id": "remap-entry",
                            "exerciseId": "custom-sync-1",
                            "sets": [
                                {
                                    "id": "remap-set",
                                    "weight": 40,
                                    "reps": 8,
                                    "position": 1,
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    )
    remapped_id = deterministic_id(
        "exercise", a, "custom-sync-1", normalize_text("Переименованный жим")
    )
    assert any(item["id"] == remapped_id for item in state["customExercises"])
    assert any(item["id"] == "custom-sync-1" for item in state["customExercises"])
    remapped_workout = next(
        item
        for item in state["workouts"]
        if item["workout"]["date"] == "2026-12-02"
    )
    assert remapped_workout["exercises"][0]["exerciseId"] == remapped_id
    assert remapped_workout["exercises"][0]["exercise"]["name_en"] == "Renamed Press"


@pytest.mark.django_db
def test_model_constraints_cleanup_and_new_ids(user_a, user_b, seeded):
    a = _uid(user_a)
    b = _uid(user_b)

    # Dataset id is unique.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Exercise.objects.create(
                id="ds-dup",
                dataset_id="0025",
                owner_id=None,
                name_en="dup",
                name_ru="dup",
                search_text="dup",
                primary_muscle_group_id="chest",
                equipment_id="barbell",
                category_id="chest",
                created_at=1,
                updated_at=1,
            )

    # WorkoutExercise uniqueness (workout, exercise).
    logged = services.log_workout(
        a,
        {
            "date": "2026-12-01",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    wid = logged["workout"]["workout"]["id"]
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            WorkoutExercise.objects.create(
                id=str(uuid.uuid4()),
                workout_id=wid,
                exercise_id="ds-0025",
                position=2,
                created_at=1,
                updated_at=1,
            )

    # Secondary muscle link uniqueness.
    links = list(
        ExerciseSecondaryMuscleGroup.objects.filter(exercise_id="ds-0025")
    )
    assert links
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ExerciseSecondaryMuscleGroup.objects.create(
                exercise_id="ds-0025",
                muscle_group_id=links[0].muscle_group_id,
                position=99,
            )

    # Alias uniqueness per exercise/normalized alias (global dataset alias and user alias).
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ExerciseAlias.objects.create(
                id=str(uuid.uuid4()),
                exercise_id="ds-0025",
                alias="Жим штанги лёжа",
                normalized_alias=normalize_text("Жим штанги лёжа"),
                locale="ru",
                user_id=None,
                source="dataset",
            )

    # Exercise referenced by workout sets is protected from hard deletion.
    with pytest.raises(ProtectedError):
        with transaction.atomic():
            Exercise.objects.get(id="ds-0025").delete()

    # New custom records without explicit id receive UUID strings and ms timestamps.
    created = services.create_custom_exercise(
        a, {"name": "Cleanup Press", "muscleGroup": "back", "equipment": "cable"}
    )
    custom_id = created["id"]
    uuid.UUID(custom_id)
    custom_row = Exercise.objects.get(id=custom_id)
    assert custom_row.created_at > 1_000_000_000_000
    assert custom_row.updated_at > 1_000_000_000_000

    # B has data that must survive A's cleanup.
    b_logged = services.log_workout(
        b,
        {
            "date": "2026-12-02",
            "exercises": [
                {"exercise": "ds-0043", "sets": [{"weight": 100, "reps": 5}]}
            ],
        },
    )
    b_custom = services.create_custom_exercise(
        b, {"name": "B Custom", "muscleGroup": "chest", "equipment": "barbell"}
    )
    b_custom_id = b_custom["id"]

    # Add a profile and secondary/alias rows for A.
    services.get_or_create_profile(a)
    counts = services.delete_user_training_data(a)
    assert counts["workouts"] >= 1
    assert counts["exercises"] == 1
    assert counts["profiles"] == 1
    assert not Workout.objects.filter(user_id=a).exists()
    assert not WorkoutSet.objects.filter(workout__user_id=a).exists()
    assert not WorkoutExercise.objects.filter(workout__user_id=a).exists()
    assert not Exercise.objects.filter(owner_id=a).exists()
    assert not ExerciseAlias.objects.filter(user_id=a).exists()
    assert not ExerciseSecondaryMuscleGroup.objects.filter(
        exercise__owner_id=a
    ).exists()
    assert not UserProfile.objects.filter(user_id=a).exists()

    # Other user's rows remain intact.
    assert Workout.objects.filter(id=b_logged["workout"]["workout"]["id"]).exists()
    assert Exercise.objects.filter(id=b_custom_id, owner_id=b).exists()
    assert services.get_workout(b, {"id": b_logged["workout"]["workout"]["id"]})

    # Idempotent cleanup and empty sync state.
    assert services.delete_user_training_data(a) == {
        "workouts": 0,
        "workout_sets": 0,
        "workout_exercises": 0,
        "exercise_aliases": 0,
        "exercise_secondary_muscles": 0,
        "exercises": 0,
        "profiles": 0,
    }
    state = services.get_sync_state(a)
    assert state["workouts"] == []
    assert state["customExercises"] == []
    assert isinstance(state["syncedAt"], int)


@pytest.mark.django_db
def test_training_bounds_times_and_sync_validation(user_a, user_b, seeded):
    a = _uid(user_a)
    b = _uid(user_b)

    # Overflowing/NaN values are rejected instead of raising or being stored.
    for bad_weight in (10**400, float("nan"), float("inf"), "70", True):
        with pytest.raises(ToolError) as exc:
            services.validate_weight(bad_weight)
        assert exc.value.code == "INVALID_INPUT"
    for bad_reps in (10**400, float("nan"), float("inf"), 1.5, "5"):
        with pytest.raises(ToolError) as exc:
            services.validate_reps(bad_reps)
        assert exc.value.code == "INVALID_INPUT"

    with pytest.raises(ToolError) as exc:
        services.log_workout(
            a,
            {
                "date": "2026-12-01",
                "exercises": [
                    {"exercise": "ds-0025", "sets": [{"weight": 10**400, "reps": 5}]}
                ],
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert not Workout.objects.filter(user_id=a).exists()

    # Sync rejects fractional reps instead of silently truncating them.
    wid = str(uuid.uuid4())
    with pytest.raises(ToolError) as exc:
        services.sync_training(
            a,
            {
                "workouts": [
                    {
                        "workout": {"id": wid, "date": "2026-12-01"},
                        "exercises": [
                            {
                                "exerciseId": "ds-0025",
                                "sets": [
                                    {"id": wid + "-s1", "weight": 50, "reps": 5.5}
                                ],
                            }
                        ],
                    }
                ]
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert not Workout.objects.filter(id=wid).exists()

    # Invalid workout time is rejected both in sync and CRUD updates.
    with pytest.raises(ToolError) as exc:
        services.sync_training(
            a,
            {
                "workouts": [
                    {
                        "workout": {
                            "id": wid,
                            "date": "2026-12-01",
                            "startTime": "25:00",
                        },
                        "exercises": [],
                    }
                ]
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert not Workout.objects.filter(id=wid).exists()

    logged = services.log_workout(
        a,
        {
            "date": "2026-12-01",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    workout_id = logged["workout"]["workout"]["id"]
    with pytest.raises(ToolError) as exc:
        services.update_workout(a, workout_id, {"start_time": "9:30"})
    assert exc.value.code == "INVALID_INPUT"

    # The same set id cannot be attached to two exercises in one payload.
    dup_wid = str(uuid.uuid4())
    with pytest.raises(ToolError) as exc:
        services.sync_training(
            a,
            {
                "workouts": [
                    {
                        "workout": {"id": dup_wid, "date": "2026-12-01"},
                        "exercises": [
                            {
                                "exerciseId": "ds-0025",
                                "sets": [
                                    {"id": dup_wid + "-dup", "weight": 50, "reps": 5}
                                ],
                            },
                            {
                                "exerciseId": "ds-0100",
                                "sets": [
                                    {"id": dup_wid + "-dup", "weight": 40, "reps": 8}
                                ],
                            },
                        ],
                    }
                ]
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert "appears twice" in exc.value.message
    assert not Workout.objects.filter(id=dup_wid).exists()

    # Another user's custom exercise cannot be referenced in a workout.
    custom = services.create_custom_exercise(
        a, {"name": "A Private Press", "muscleGroup": "chest", "equipment": "barbell"}
    )
    foreign_wid = str(uuid.uuid4())
    with pytest.raises(ToolError) as exc:
        services.sync_training(
            b,
            {
                "workouts": [
                    {
                        "workout": {"id": foreign_wid, "date": "2026-12-02"},
                        "exercises": [
                            {
                                "exerciseId": custom["id"],
                                "sets": [{"id": foreign_wid + "-s", "weight": 30, "reps": 5}],
                            }
                        ],
                    }
                ]
            },
        )
    assert exc.value.code == "INVALID_INPUT"
    assert "Unknown exercises" in exc.value.message
    assert not Workout.objects.filter(user_id=b).exists()
    assert Exercise.objects.get(id=custom["id"]).owner_id == a


@pytest.mark.django_db
def test_week_summary_deleted_sets_snapshot_ids_and_week_usage(user_a, seeded):
    a = _uid(user_a)

    logged = services.log_workout(
        a,
        {
            "date": "2026-12-01",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 80, "reps": 5}]}
            ],
        },
    )
    workout_id = logged["workout"]["workout"]["id"]
    entry_id = logged["workout"]["exercises"][0]["id"]
    set_id = logged["workout"]["exercises"][0]["sets"][0]["id"]
    snapshot = services.workout_snapshot(a, workout_id)

    # A workout with all sets soft-deleted still counts as a workout.
    services.delete_set(a, set_id)
    summary = services.get_week_summary(a, {"from": "2026-12-01", "to": "2026-12-02"})
    assert summary["workouts"] == 1
    assert summary["sets"] == 0
    assert summary["volume"] == 0
    assert summary["by_muscle_group"] == []
    with pytest.raises(ToolError) as exc:
        services.get_week_summary(a, {"from": "bad"})
    assert exc.value.code == "INVALID_INPUT"
    with pytest.raises(ToolError) as exc:
        services.get_week_summary(a, {"to": "2026-13-01"})
    assert exc.value.code == "INVALID_INPUT"

    # Restoring a workout snapshot preserves exercise-entry ids and active sets.
    services.restore_workout(a, snapshot)
    restored = services.get_workout(a, {"id": workout_id})
    assert restored["exercises"][0]["id"] == entry_id
    assert len(restored["exercises"][0]["sets"]) == 1
    assert services.search_exercises(a, {"query": "Жим штанги лёжа"})["items"][0][
        "usage_count"
    ] == 1

    # Usage stats ignore sets belonging to soft-deleted workouts.
    services.soft_delete_workout(a, workout_id)
    assert services.search_exercises(a, {"query": "Жим штанги лёжа"})["items"][0][
        "usage_count"
    ] == 0


@pytest.mark.django_db
def test_set_snapshot_restore_hard_delete_ownership(user_a, user_b, seeded):
    a = _uid(user_a)
    b = _uid(user_b)
    logged = services.log_workout(
        a,
        {
            "date": "2026-12-03",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 70, "reps": 5}]}
            ],
        },
    )
    set_id = logged["workout"]["exercises"][0]["sets"][0]["id"]
    snapshot = services.set_snapshot(a, set_id)
    services.delete_set(a, set_id)

    with pytest.raises(ToolError) as exc:
        services.restore_set(snapshot, b)
    assert exc.value.code == "SET_NOT_FOUND"
    assert services.set_snapshot(a, set_id)["set"]["deletedAt"] is not None

    services.hard_delete_set(set_id, b)
    assert services.set_snapshot(a, set_id) is not None

    services.restore_set(snapshot, a)
    assert services.set_snapshot(a, set_id)["set"]["deletedAt"] is None
    services.hard_delete_set(set_id, a)
    assert services.set_snapshot(a, set_id) is None
