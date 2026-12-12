from __future__ import annotations

import asyncio

from .conftest import BASE, mcp_call, oauth_token, tool


def test_tools_and_vocabulary(client, user_a):
    _cookie, auth = user_a
    token = oauth_token(client, _cookie, resource=f"{BASE}/mcp")["access_token"]
    status, payload = mcp_call(client, token, "tools/list", {})
    assert status == 200
    names = [item["name"] for item in payload["result"]["tools"]]
    for name in (
        "get_exercise_facets",
        "search_exercises",
        "log_workout",
        "get_week_summary",
        "delete_workout",
        "undo_last_change",
    ):
        assert name in names

    facets = tool(client, token, "get_exercise_facets", {})
    assert len(facets["muscle_groups"]) == 11
    assert len(facets["equipment"]) == 28
    assert len(facets["categories"]) == 10
    assert len(facets["targets"]) == 19
    quads = next(item for item in facets["muscle_groups"] if item["id"] == "quads")
    assert quads["exercise_count"] > 0

    by_id = tool(client, token, "search_exercises", {"muscle_group": "quads", "equipment": "barbell"})
    by_label = tool(client, token, "search_exercises", {"muscle_group": "Квадрицепсы", "equipment": "Штанга"})
    assert [item["id"] for item in by_id["items"]] == [item["id"] for item in by_label["items"]]
    assert "ds-0043" in [item["id"] for item in by_id["items"]]

    card = tool(client, token, "get_exercise", {"name": "Жим штанги лёжа"})
    assert card["ok"] is True
    assert card["exercise"]["instructions_ru"]
    assert card["exercise"]["media_url"].endswith("videos/0025.gif")
    assert card["exercise"]["aliases"]
    typo = tool(client, token, "get_exercise", {"name": "Жим штанг лежа"})
    assert typo["exercise"]["id"] == "ds-0025"


def test_log_history_and_idempotency(client, user_a):
    _cookie, auth = user_a
    token = oauth_token(client, _cookie, resource=f"{BASE}/mcp")["access_token"]
    first = tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "test-log-1",
            "date": "2026-11-30",
            "note": "first",
            "exercises": [
                {"exercise": "Жим штанги лёжа", "sets": [{"weight": 80, "reps": 5}, {"weight": 80, "reps": 5}]}
            ],
        },
    )
    assert first["ok"] is True
    assert first["duplicate"] is False
    workout_id = first["workout"]["workout"]["id"]
    second = tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "test-log-1",
            "date": "2026-11-30",
            "exercises": [{"exercise": "Жим штанги лёжа", "sets": [{"weight": 80, "reps": 5}]}],
        },
    )
    assert second["duplicate"] is True
    assert second["workout"]["workout"]["id"] == workout_id

    summary = tool(client, token, "get_week_summary", {"from": "2026-11-30", "to": "2026-12-01"})
    assert summary["workouts"] == 1
    assert summary["sets"] == 2
    assert summary["volume"] == 800
    assert summary["by_muscle_group"][0]["id"] == "chest"
    assert summary["by_muscle_group"][0]["label_ru"] == "Грудь"

    history = tool(client, token, "get_exercise_history", {"exercise": "Жим штанги лёжа"})
    assert history["exercise"]["primary_muscle_group"]["label_ru"] == "Грудь"
    assert history["exercise"]["equipment"]["label_ru"] == "Штанга"
    assert len(history["sessions"]) == 1
    assert history["stats"]["pr"] == 80

    workout = tool(client, token, "get_workout", {"id": workout_id})
    assert workout["workout"]["workout"]["id"] == workout_id
    assert workout["workout"]["exercises"][0]["volume"] == 800

    listing = tool(client, token, "list_workouts", {"from": "2026-11-30", "to": "2026-11-30"})
    assert len(listing["items"]) == 1
    assert listing["items"][0]["exercises"][0]["id"] == "ds-0025"

    card = tool(client, token, "get_exercise", {"name": "Жим штанги лёжа"})
    assert card["exercise"]["pr"] == 80
    assert card["exercise"]["e1rm"] > 90


def test_negative_mcp_cases(client, user_a, user_b):
    _cookie_a, _auth_a = user_a
    _cookie_b, _auth_b = user_b
    token_a = oauth_token(client, _cookie_a, resource=f"{BASE}/mcp")["access_token"]
    token_b = oauth_token(client, _cookie_b, resource=f"{BASE}/mcp")["access_token"]
    ambiguous = tool(
        client,
        token_a,
        "log_workout",
        {
            "request_id": "ambiguous-1",
            "exercises": [{"exercise": "Жим", "sets": [{"weight": 50, "reps": 5}]}],
        },
    )
    assert ambiguous["ok"] is False
    assert ambiguous["error"]["code"] == "AMBIGUOUS_EXERCISE"
    assert len(ambiguous["candidates"]) > 1

    created = tool(
        client,
        token_a,
        "log_workout",
        {
            "request_id": "foreign-owner-1",
            "date": "2026-11-19",
            "exercises": [{"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}],
        },
    )
    workout_id = created["workout"]["workout"]["id"]
    foreign = tool(client, token_b, "get_workout", {"id": workout_id})
    assert foreign["ok"] is False
    assert foreign["error"]["code"] == "WORKOUT_NOT_FOUND"

    read_only = oauth_token(client, _cookie_a, resource=f"{BASE}/mcp", scope="gymlog:read")
    status, payload = mcp_call(
        client,
        read_only["access_token"],
        "tools/call",
        {
            "name": "log_workout",
            "arguments": {
                "request_id": "read-only-1",
                "exercises": [{"exercise": "Жим штанги лёжа", "sets": [{"weight": 50, "reps": 5}]}],
            },
        },
    )
    assert status == 403
    assert "insufficient_scope" in payload["error"]


def test_delete_preview_expiry_and_undo(client, user_a):
    _cookie, _auth = user_a
    token = oauth_token(client, _cookie, resource=f"{BASE}/mcp")["access_token"]
    created = tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "delete-create-1",
            "date": "2026-11-18",
            "exercises": [{"exercise": "ds-0025", "sets": [{"weight": 70, "reps": 5}]}],
        },
    )
    workout_id = created["workout"]["workout"]["id"]
    preview = tool(
        client, token, "delete_workout", {"request_id": "delete-preview-1", "workout_id": workout_id}
    )
    assert preview["requires_confirmation"] is True
    assert preview["confirm_token"]

    async def expire():
        from sqlalchemy import update

        from app.db import get_session_factory
        from app.models import PendingAction

        factory = get_session_factory()
        async with factory() as session:
            await session.execute(
                update(PendingAction)
                .where(PendingAction.id == preview["confirm_token"])
                .values(expires_at=1)
            )
            await session.commit()

    asyncio.run(expire())
    expired = tool(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-expired-1",
            "workout_id": workout_id,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert expired["ok"] is False
    assert expired["error"]["code"] == "CONFIRM_EXPIRED"

    preview2 = tool(
        client, token, "delete_workout", {"request_id": "delete-preview-2", "workout_id": workout_id}
    )
    deleted = tool(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-exec-1",
            "workout_id": workout_id,
            "confirm_token": preview2["confirm_token"],
        },
    )
    assert deleted["ok"] is True
    assert tool(client, token, "get_workout", {"id": workout_id})["ok"] is False
    undone = tool(client, token, "undo_last_change", {"request_id": "undo-1"})
    assert undone["ok"] is True
    assert undone["undone_tool"] == "delete_workout"
    assert tool(client, token, "get_workout", {"id": workout_id})["ok"] is True
