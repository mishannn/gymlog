from __future__ import annotations

import uuid

from .conftest import api


def sync_push(client, token, body):
    return api(client, token, "/api/sync", "POST", body)


def get_state(client, token):
    response = api(client, token, "/api/sync")
    assert response.status_code == 200, response.text
    return response.json()


def find_workout(state, workout_id):
    return next(item for item in state["workouts"] if item["workout"]["id"] == workout_id)


def test_sync_union_notes_and_set_edits(client, user_b):
    _cookie, auth = user_b
    token = auth["access_token"]
    workout_id = str(uuid.uuid4())
    first = sync_push(
        client,
        token,
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-29", "note": "first", "createdAt": 1, "updatedAt": 1},
                    "exercises": [
                        {
                            "id": "entry-1",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [{"id": "set-1", "position": 1, "weight": 80, "reps": 5, "createdAt": 1, "updatedAt": 1}],
                        }
                    ],
                }
            ]
        },
    )
    assert first.status_code == 200, first.text
    state = first.json()
    workout = find_workout(state, workout_id)
    assert len(workout["exercises"][0]["sets"]) == 1

    second = sync_push(
        client,
        token,
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-29", "note": "second", "createdAt": 1, "updatedAt": 2},
                    "exercises": [
                        {
                            "id": "entry-1",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [
                                {"id": "set-2", "position": 2, "weight": 85, "reps": 5, "createdAt": 2, "updatedAt": 2},
                                {"id": "set-1", "position": 1, "weight": 82.5, "reps": 5, "createdAt": 2, "updatedAt": 2},
                            ],
                        }
                    ],
                }
            ]
        },
    )
    assert second.status_code == 200, second.text
    workout = find_workout(second.json(), workout_id)
    sets = workout["exercises"][0]["sets"]
    assert len(sets) == 2
    assert next(item for item in sets if item["id"] == "set-1")["weight"] == 82.5
    assert "---" in workout["workout"]["note"]

    repeat = sync_push(
        client,
        token,
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-29", "note": "second", "createdAt": 1, "updatedAt": 2},
                    "exercises": [
                        {
                            "id": "entry-1",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [
                                {"id": "set-2", "position": 2, "weight": 85, "reps": 5, "createdAt": 2, "updatedAt": 2},
                                {"id": "set-1", "position": 1, "weight": 82.5, "reps": 5, "createdAt": 2, "updatedAt": 2},
                            ],
                        }
                    ],
                }
            ]
        },
    )
    assert repeat.status_code == 200
    assert len(find_workout(repeat.json(), workout_id)["exercises"][0]["sets"]) == 2

    fetched = get_state(client, token)
    assert find_workout(fetched, workout_id)["exercises"][0]["exercise"]["primary_muscle_group"]["label_ru"] == "Грудь"


def test_sync_workout_and_set_tombstones(client, user_b):
    _cookie, auth = user_b
    token = auth["access_token"]
    workout_id = str(uuid.uuid4())
    set_one = f"{workout_id}-set-1"
    set_two = f"{workout_id}-set-2"
    created = sync_push(
        client,
        token,
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-23", "createdAt": 10, "updatedAt": 10},
                    "exercises": [
                        {
                            "id": f"{workout_id}-entry",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [
                                {"id": set_one, "position": 1, "weight": 70, "reps": 5, "createdAt": 10, "updatedAt": 10},
                                {"id": set_two, "position": 2, "weight": 70, "reps": 5, "createdAt": 10, "updatedAt": 10},
                            ],
                        }
                    ],
                }
            ]
        },
    )
    assert created.status_code == 200

    deleted = sync_push(client, token, {"workouts": [], "deletedSetIds": [set_one]})
    assert deleted.status_code == 200
    sets = find_workout(deleted.json(), workout_id)["exercises"][0]["sets"]
    assert next(item for item in sets if item["id"] == set_one)["deletedAt"] is not None
    assert next(item for item in sets if item["id"] == set_two)["deletedAt"] is None

    repeated = sync_push(client, token, {"workouts": [], "deletedSetIds": [set_one]})
    repeated_set = next(
        item
        for item in find_workout(repeated.json(), workout_id)["exercises"][0]["sets"]
        if item["id"] == set_one
    )
    assert repeated_set["deletedAt"] == next(
        item for item in sets if item["id"] == set_one
    )["deletedAt"]

    stale = sync_push(
        client,
        token,
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-23", "createdAt": 10, "updatedAt": 20},
                    "exercises": [
                        {
                            "id": f"{workout_id}-entry",
                            "exerciseId": "ds-0025",
                            "position": 1,
                            "sets": [
                                {"id": set_one, "position": 1, "weight": 99, "reps": 5, "createdAt": 10, "updatedAt": 20},
                                {"id": set_two, "position": 2, "weight": 70, "reps": 5, "createdAt": 10, "updatedAt": 10},
                            ],
                        }
                    ],
                }
            ]
        },
    )
    assert stale.status_code == 200
    stale_set = next(
        item
        for item in find_workout(stale.json(), workout_id)["exercises"][0]["sets"]
        if item["id"] == set_one
    )
    assert stale_set["deletedAt"] is not None
    assert stale_set["weight"] == 70

    removed = sync_push(client, token, {"workouts": [], "deletedWorkoutIds": [workout_id]})
    assert removed.status_code == 200
    assert find_workout(removed.json(), workout_id)["workout"]["deletedAt"] is not None

    stale_workout = sync_push(
        client,
        token,
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-24", "createdAt": 10, "updatedAt": 99},
                    "exercises": [],
                }
            ]
        },
    )
    assert stale_workout.status_code == 200
    value = find_workout(stale_workout.json(), workout_id)["workout"]
    assert value["deletedAt"] is not None
    assert value["date"] == "2026-11-23"


def test_sync_foreign_ids_and_unknown_exercises(client, user_a, user_b):
    _cookie_a, auth_a = user_a
    _cookie_b, auth_b = user_b
    workout_id = str(uuid.uuid4())
    created = sync_push(
        client,
        auth_a["access_token"],
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
                    "exercises": [
                        {
                            "id": "a-entry",
                            "exerciseId": "ds-0025",
                            "sets": [{"id": "a-set", "weight": 60, "reps": 5, "position": 1}],
                        }
                    ],
                }
            ]
        },
    )
    assert created.status_code == 200
    intruded = sync_push(
        client,
        auth_b["access_token"],
        {
            "workouts": [
                {
                    "workout": {"id": workout_id, "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
                    "exercises": [],
                }
            ]
        },
    )
    assert intruded.status_code == 409
    state = get_state(client, auth_a["access_token"])
    workout = next(item for item in state["workouts"] if item["workout"]["id"] == workout_id)
    assert [item["id"] for item in workout["exercises"][0]["sets"]] == ["a-set"]

    foreign_delete = sync_push(
        client, auth_b["access_token"], {"workouts": [], "deletedWorkoutIds": [workout_id]}
    )
    assert foreign_delete.status_code == 409
    foreign_set = sync_push(
        client, auth_b["access_token"], {"workouts": [], "deletedSetIds": ["a-set"]}
    )
    assert foreign_set.status_code == 409

    unknown = sync_push(
        client,
        auth_b["access_token"],
        {
            "workouts": [
                {
                    "workout": {"id": str(uuid.uuid4()), "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
                    "exercises": [
                        {"exerciseId": "not-an-exercise", "sets": [{"id": "unknown-set", "weight": 10, "reps": 5}]}
                    ],
                }
            ]
        },
    )
    assert unknown.status_code == 400
    assert "Unknown exercises" in unknown.json()["error"]["message"]


def test_custom_exercises_and_deletions(client, user_b):
    _cookie, auth = user_b
    token = auth["access_token"]
    first = sync_push(
        client,
        token,
        {
            "workouts": [],
            "customExercises": [
                {
                    "id": "custom-1",
                    "name": "My Press",
                    "nameRu": "Мой жим",
                    "category": "chest",
                    "equipment": "barbell",
                    "target": "pectorals",
                    "muscleGroup": "chest",
                    "secondaryMuscles": [],
                    "instructionStepsRu": ["step"],
                    "isActive": True,
                    "createdAt": 1,
                    "updatedAt": 1,
                }
            ],
        },
    )
    assert first.status_code == 200
    second = sync_push(
        client,
        token,
        {
            "workouts": [],
            "customExercises": [
                {
                    "id": "custom-1",
                    "name": "Other Press",
                    "nameRu": "Другой жим",
                    "category": "chest",
                    "equipment": "barbell",
                    "target": "pectorals",
                    "muscleGroup": "chest",
                    "secondaryMuscles": [],
                    "instructionStepsRu": ["step"],
                    "isActive": True,
                    "createdAt": 2,
                    "updatedAt": 2,
                }
            ],
        },
    )
    assert second.status_code == 200
    names = sorted(item["name"] for item in second.json()["customExercises"] if item["name"] in ("My Press", "Other Press"))
    assert names == ["My Press", "Other Press"]


def test_sync_rejects_duplicate_records(client, user_b):
    _cookie, auth = user_b
    token = auth["access_token"]
    workout = {
        "workout": {"id": "dupe-workout", "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
        "exercises": [{"exerciseId": "ds-0025", "sets": [{"id": "dupe-set", "weight": 10, "reps": 5}]}],
    }
    response = sync_push(client, token, {"workouts": [workout, workout]})
    assert response.status_code == 400
    assert "appears twice" in response.json()["error"]["message"]
