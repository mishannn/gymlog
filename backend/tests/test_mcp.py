"""Strict JSON-RPC tests for the Django MCP contour (all 28 tools)."""

from __future__ import annotations

import json
import uuid

import pytest
from django.conf import settings
from django.test import Client

from apps.accounts import services as account_services
from apps.accounts.models import User
from apps.common.timeutil import now_ms
from apps.mcp_api.models import IdempotencyKey, McpAudit, PendingAction
from apps.mcp_api.services import cleanup_user_mcp_data
from apps.nutrition import services as nutrition_services
from apps.nutrition.models import FoodItem, Meal, MealItem
from apps.oauth import services as oauth_services
from apps.training import services as training_services
from apps.training.models import Exercise, Workout, WorkoutSet

pytestmark = pytest.mark.django_db

MCP_RESOURCE = settings.PUBLIC_BASE_URL + "/mcp"
READ_SCOPE = "gymlog:read"
WRITE_SCOPE = "gymlog:write"
ALL_SCOPES = [READ_SCOPE, WRITE_SCOPE]


@pytest.fixture(autouse=True)
def seeded_catalog(db):
    if Exercise.objects.count() < 100:
        training_services.seed_dataset(
            training_services.load_dataset_catalog(), now=1000
        )


def make_user(prefix: str = "mcp") -> User:
    email = f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"
    return User.objects.create_user(email=email, password="password12345", name=prefix)


def make_token(user: User, scopes: list[str] | None = None, resource: str | None = None) -> str:
    return oauth_services.create_access_token(
        user,
        "client_gymlog_agent",
        list(ALL_SCOPES if scopes is None else scopes),
        resource or MCP_RESOURCE,
    )


def raw_post(client: Client, body, token: str | None = None, content_type="application/json"):
    headers = {}
    if token is not None:
        headers["HTTP_AUTHORIZATION"] = "Bearer " + token
    if isinstance(body, (dict, list)):
        body = json.dumps(body)
    return client.post("/mcp", data=body, content_type=content_type, **headers)


def mcp_call(client: Client, token: str, method: str, params=None, *, rpc_id=1):
    message = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
    if params is not None:
        message["params"] = params
    response = raw_post(client, message, token)
    assert response.status_code == 200, response.content
    return response.json()


def call_tool(client: Client, token: str, name: str, arguments: dict | None = None):
    payload = mcp_call(
        client,
        token,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
    )
    assert "result" in payload, payload
    result = payload["result"]
    assert result["isError"] is False, result
    content = result["content"]
    assert len(content) == 1 and content[0]["type"] == "text"
    assert json.loads(content[0]["text"]) == result["structuredContent"]
    return result["structuredContent"]


def call_tool_error(client: Client, token: str, name: str, arguments: dict | None = None):
    payload = mcp_call(
        client,
        token,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
    )
    assert "result" in payload, payload
    result = payload["result"]
    assert result["isError"] is True, result
    content = result["content"]
    assert len(content) == 1 and content[0]["type"] == "text"
    assert json.loads(content[0]["text"]) == result["structuredContent"]
    return result["structuredContent"]


def test_protocol_auth_scopes_batches_notifications_and_limit():
    user = make_user("proto")
    token = make_token(user)
    read_only = make_token(user, [READ_SCOPE])
    write_only = make_token(user, [WRITE_SCOPE])
    client = Client()

    # Only POST is accepted.
    get_resp = client.get("/mcp", HTTP_AUTHORIZATION="Bearer " + token)
    assert get_resp.status_code == 405
    assert get_resp["Allow"] == "POST"
    assert get_resp.json() == {
        "ok": False,
        "error": {"code": "METHOD_NOT_ALLOWED", "message": "Method not allowed."},
    }

    # Missing / empty / invalid / wrong-audience bearer tokens.
    missing = raw_post(client, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert missing.status_code == 401
    assert missing.json() == {
        "error": "invalid_token",
        "error_description": "Authentication required.",
    }
    assert missing["WWW-Authenticate"] == (
        'Bearer resource_metadata="'
        + settings.PUBLIC_BASE_URL
        + '/.well-known/oauth-protected-resource/mcp"'
    )

    empty = client.post(
        "/mcp",
        data="{}",
        content_type="application/json",
        HTTP_AUTHORIZATION="Bearer ",
    )
    assert empty.status_code == 401
    assert empty.json()["error_description"] == "Empty access token."

    bad = raw_post(client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, "not-a-jwt")
    assert bad.status_code == 401
    assert bad.json()["error"] == "invalid_token"
    assert 'error="invalid_token"' in bad["WWW-Authenticate"]
    assert "resource_metadata=" in bad["WWW-Authenticate"]

    wrong_aud = make_token(user, resource=settings.PUBLIC_BASE_URL + "/api")
    wrong_aud_resp = raw_post(
        client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, wrong_aud
    )
    assert wrong_aud_resp.status_code == 401

    # Per-request scope checks: write tools require write, list/read require read.
    forbidden = raw_post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "log_workout", "arguments": {}},
        },
        read_only,
    )
    assert forbidden.status_code == 403
    assert forbidden.json() == {
        "error": "insufficient_scope",
        "error_description": "Missing required scope gymlog:write",
    }
    assert forbidden["WWW-Authenticate"] == (
        'Bearer error="insufficient_scope", scope="gymlog:write", '
        'resource_metadata="'
        + settings.PUBLIC_BASE_URL
        + '/.well-known/oauth-protected-resource/mcp"'
    )
    assert mcp_call(client, read_only, "tools/list")["result"]["tools"]

    list_forbidden = raw_post(
        client,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        write_only,
    )
    assert list_forbidden.status_code == 403
    assert list_forbidden.json()["error_description"] == "Missing required scope gymlog:read"

    # initialize / ping / lists / errors.
    init = mcp_call(
        client,
        token,
        "initialize",
        {"protocolVersion": "2025-06-18"},
    )["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["capabilities"] == {"tools": {"listChanged": False}}
    assert init["serverInfo"] == {"name": "gymlog", "version": "0.1.0"}
    assert init["instructions"] == (
        "Gymlog workout and nutrition diary. Start with get_context, get_exercise_facets "
        "or search_food_items, then search and write. All write tools require request_id."
    )
    default_init = mcp_call(client, token, "initialize")["result"]
    assert default_init["protocolVersion"] == "2025-03-26"
    assert mcp_call(client, token, "ping")["result"] == {}
    assert mcp_call(client, token, "resources/list")["result"] == {"resources": []}
    assert mcp_call(client, token, "prompts/list")["result"] == {"prompts": []}

    unknown_method = mcp_call(client, token, "does/not/exist")
    assert unknown_method["error"] == {
        "code": -32601,
        "message": "Method not found",
    }
    missing_method = mcp_call(client, token, "")
    assert missing_method["error"] == {
        "code": -32600,
        "message": "Invalid Request",
    }
    missing_tool_name = mcp_call(
        client, token, "tools/call", {"arguments": {}}
    )
    assert missing_tool_name["error"] == {
        "code": -32602,
        "message": "Unknown tool",
    }
    unknown_tool = call_tool_error(client, token, "nope")
    assert unknown_tool["error"]["code"] == "INVALID_INPUT"
    assert unknown_tool["error"]["message"] == "Unknown tool: nope"

    # Notifications: 202 with empty body.
    notification = raw_post(
        client,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        token,
    )
    assert notification.status_code == 202
    assert notification.content == b""
    no_id = raw_post(client, {"jsonrpc": "2.0", "method": "ping"}, token)
    assert no_id.status_code == 202 and no_id.content == b""
    no_id_empty = raw_post(client, {"jsonrpc": "2.0", "params": {}}, token)
    assert no_id_empty.status_code == 202 and no_id_empty.content == b""

    # Batches.
    batch = raw_post(
        client,
        [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ],
        token,
    )
    assert batch.status_code == 200
    batch_payload = batch.json()
    assert isinstance(batch_payload, list) and len(batch_payload) == 2
    assert batch_payload[0]["id"] == 1 and batch_payload[0]["result"] == {}
    assert batch_payload[1]["id"] == 2 and len(batch_payload[1]["result"]["tools"]) == 28

    batch_notice = raw_post(
        client,
        [
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 7, "method": "ping"},
        ],
        token,
    )
    assert batch_notice.status_code == 200
    assert len(batch_notice.json()) == 1 and batch_notice.json()[0]["id"] == 7

    only_notifications = raw_post(
        client,
        [{"jsonrpc": "2.0", "method": "notifications/initialized"}],
        token,
    )
    assert only_notifications.status_code == 202
    assert only_notifications.content == b""

    empty_batch = raw_post(client, [], token)
    assert empty_batch.status_code == 400
    assert empty_batch.json() == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32600, "message": "Invalid Request"},
    }

    invalid_item = raw_post(client, [1], token)
    assert invalid_item.status_code == 200
    assert invalid_item.json()[0]["error"]["code"] == -32600

    # Parse errors and non-object payloads.
    for bad_body in ("{bad", "", "   ", '{"x": NaN}'):
        resp = raw_post(client, bad_body, token)
        assert resp.status_code == 400, (bad_body, resp.content)
        assert resp.json() == {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "Parse error"},
        }

    primitive = raw_post(client, "1", token)
    assert primitive.status_code == 200
    assert primitive.json() == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32600, "message": "Invalid Request"},
    }
    invalid_with_id = raw_post(client, {"jsonrpc": "2.0", "id": 5}, token)
    assert invalid_with_id.json()["id"] == 5
    assert invalid_with_id.json()["error"]["code"] == -32600

    # tools/list catalog: all 28 tools and exact schema highlights.
    tools = mcp_call(client, token, "tools/list")["result"]["tools"]
    names = [item["name"] for item in tools]
    expected_names = [
        "get_exercise_facets",
        "list_muscle_groups",
        "list_equipment",
        "list_exercise_categories",
        "search_exercises",
        "get_exercise",
        "get_context",
        "get_workout",
        "list_workouts",
        "get_exercise_history",
        "get_week_summary",
        "log_workout",
        "append_sets",
        "update_set",
        "delete_set",
        "delete_workout",
        "create_custom_exercise",
        "set_profile",
        "undo_last_change",
        "search_food_items",
        "list_meals",
        "get_meal",
        "create_food_item",
        "update_food_item",
        "delete_food_item",
        "log_meal",
        "update_meal",
        "delete_meal",
    ]
    assert names == expected_names
    by_name = {item["name"]: item for item in tools}
    assert by_name["log_workout"]["title"] == "Log workout"
    assert by_name["log_workout"]["inputSchema"]["required"] == [
        "request_id",
        "exercises",
    ]
    assert by_name["log_workout"]["inputSchema"]["properties"]["exercises"]["items"][
        "properties"
    ]["sets"]["items"]["required"] == ["weight", "reps"]
    assert by_name["update_set"]["inputSchema"]["properties"]["weight"] == {
        "type": "number",
        "minimum": 0,
        "maximum": 500,
    }
    nutrient = by_name["create_food_item"]["inputSchema"]["properties"]["calories"]
    assert nutrient["type"] == ["number", "null"]
    assert nutrient["maximum"] == 10000
    assert by_name["create_food_item"]["inputSchema"]["required"] == [
        "request_id",
        "name",
    ]
    assert by_name["update_meal"]["inputSchema"]["properties"]["items"]["maxItems"] == 100
    assert by_name["get_meal"]["inputSchema"]["required"] == ["meal_id"]

    # 8 MiB body limit.
    oversize = b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":"' + (
        b"a" * (8 * 1024 * 1024)
    ) + b'"}}'
    too_large = raw_post(client, oversize, token)
    assert too_large.status_code == 413
    assert too_large.json() == {
        "ok": False,
        "error": {"code": "PAYLOAD_TOO_LARGE", "message": "Maximum 8 MB."},
    }


def test_catalog_and_training_read_tools():
    user = make_user("catalog")
    token = make_token(user)
    client = Client()

    facets = call_tool(client, token, "get_exercise_facets")
    assert facets["ok"] is True
    assert len(facets["muscle_groups"]) == 11
    assert len(facets["equipment"]) == 28
    assert len(facets["categories"]) == 10
    assert len(facets["targets"]) == 19
    assert facets["usage_hint"]

    groups = call_tool(
        client, token, "list_muscle_groups", {"include_counts": True}
    )
    assert groups["ok"] is True and len(groups["items"]) == 11
    assert isinstance(groups["items"][0]["exercise_count"], int)
    groups_no_counts = call_tool(client, token, "list_muscle_groups")
    assert "exercise_count" not in groups_no_counts["items"][0]

    equipment = call_tool(client, token, "list_equipment", {"kind": "free_weight"})
    assert equipment["ok"] is True and equipment["items"]
    assert all(item["kind"] == "free_weight" for item in equipment["items"])
    bad_kind = call_tool_error(client, token, "list_equipment", {"kind": "nope"})
    assert bad_kind["error"]["code"] == "INVALID_INPUT"

    categories = call_tool(client, token, "list_exercise_categories")
    assert categories["ok"] is True and len(categories["items"]) == 10

    by_id = call_tool(
        client,
        token,
        "search_exercises",
        {"muscle_group": "quads", "equipment": "barbell", "limit": 50},
    )
    by_label = call_tool(
        client,
        token,
        "search_exercises",
        {"muscle_group": "Квадрицепсы", "equipment": "Штанга", "limit": 50},
    )
    ids = [item["id"] for item in by_id["items"]]
    assert ids == [item["id"] for item in by_label["items"]]
    assert "ds-0043" in ids
    secondary = call_tool(
        client,
        token,
        "search_exercises",
        {"query": "жим", "include_secondary": True, "limit": 5},
    )
    assert secondary["ok"] is True and 0 < len(secondary["items"]) <= 5
    empty = call_tool_error(client, token, "search_exercises")
    assert empty["error"]["code"] == "EMPTY_QUERY"
    unknown = call_tool_error(client, token, "search_exercises", {"muscle_group": "nope"})
    assert unknown["error"]["code"] == "UNKNOWN_FACET"

    card = call_tool(client, token, "get_exercise", {"name": "Жим штанги лёжа"})
    assert card["ok"] is True
    assert card["exercise"]["id"] == "ds-0025"
    assert "videos/0025" in card["exercise"]["media_url"]
    typo = call_tool(client, token, "get_exercise", {"name": "Жим штанг лежа"})
    assert typo["exercise"]["id"] == "ds-0025"
    missing = call_tool_error(client, token, "get_exercise")
    assert missing["error"]["code"] == "INVALID_INPUT"

    context = call_tool(client, token, "get_context")
    assert context["ok"] is True
    assert context["profile"]["timezone"] == "Europe/Moscow"
    assert context["profile"]["experience"] == "intermediate"
    assert context["profile"]["days_per_week"] == 4
    assert context["last_workout"] is None
    assert context["week"]["workouts"] == 0
    assert context["usage_hint"]


def test_workout_writes_idempotency_audit_and_undo_chain():
    user = make_user("workouts")
    other = make_user("workouts-other")
    token = make_token(user)
    other_token = make_token(other)
    client = Client()

    first = call_tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "test-log-1",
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
    assert first["ok"] is True and first["duplicate"] is False
    assert first["resolved_date"] == "2026-11-30"
    workout_id = first["workout"]["workout"]["id"]
    assert first["workout"]["workout"]["source"] == "mcp"
    assert len(first["exercises"]) == 1 and first["exercises"][0]["id"] == "ds-0025"

    replay = call_tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "test-log-1",
            "date": "2026-12-01",
            "exercises": [
                {
                    "exercise": "ds-0025",
                    "sets": [{"weight": 10, "reps": 1}],
                }
            ],
        },
    )
    assert replay["duplicate"] is True
    assert replay["workout"]["workout"]["id"] == workout_id
    assert Workout.objects.filter(user_id=user.id).count() == 1

    missing_rid = call_tool_error(
        client,
        token,
        "log_workout",
        {
            "date": "2026-12-01",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 10, "reps": 5}]}
            ],
        },
    )
    assert missing_rid["error"]["code"] == "INVALID_INPUT"
    assert missing_rid["error"]["message"] == "request_id is required for any write tool."

    mismatch = call_tool_error(
        client,
        token,
        "append_sets",
        {
            "request_id": "test-log-1",
            "workout_id": workout_id,
            "exercise": "ds-0025",
            "sets": [{"weight": 10, "reps": 5}],
        },
    )
    assert mismatch["error"]["code"] == "DUPLICATE_REQUEST_MISMATCH"
    assert "log_workout" in mismatch["error"]["message"]

    # Invalid exercise input is rejected before idempotency writes.
    no_exercises = call_tool_error(
        client, token, "log_workout", {"request_id": "empty-log", "exercises": []}
    )
    assert no_exercises["error"]["code"] == "INVALID_INPUT"
    no_sets = call_tool_error(
        client,
        token,
        "log_workout",
        {
            "request_id": "empty-sets",
            "exercises": [{"exercise": "ds-0025", "sets": []}],
        },
    )
    assert no_sets["error"]["code"] == "INVALID_INPUT"

    # Reads.
    summary = call_tool(
        client, token, "get_week_summary", {"from": "2026-11-30", "to": "2026-12-01"}
    )
    assert summary["workouts"] == 1
    assert summary["sets"] == 2
    assert summary["volume"] == 800
    assert summary["by_muscle_group"][0]["id"] == "chest"
    assert summary["by_muscle_group"][0]["label_ru"] == "Грудь"
    summary_alt = call_tool(
        client, token, "get_week_summary", {"from_date": "2026-11-30", "to_date": "2026-12-01"}
    )
    assert summary_alt["sets"] == 2

    history = call_tool(
        client, token, "get_exercise_history", {"exercise": "Жим штанги лёжа"}
    )
    assert len(history["sessions"]) == 1
    assert history["stats"]["pr"] == 80

    workout = call_tool(client, token, "get_workout", {"id": workout_id})
    assert workout["workout"]["workout"]["id"] == workout_id
    assert workout["workout"]["exercises"][0]["volume"] == 800
    by_date = call_tool(client, token, "get_workout", {"date": "2026-11-30"})
    assert by_date["workout"]["workout"]["id"] == workout_id
    assert call_tool_error(client, token, "get_workout")["error"]["code"] == "INVALID_INPUT"

    listing = call_tool(
        client,
        token,
        "list_workouts",
        {"from": "2026-11-30", "to": "2026-11-30"},
    )
    assert len(listing["items"]) == 1
    item = listing["items"][0]
    assert item["set_count"] == 2
    assert item["volume"] == 800
    assert item["exercises"][0]["id"] == "ds-0025"
    assert len(item["exercises"]) == len({ref["id"] for ref in item["exercises"]})
    listing_alt = call_tool(
        client,
        token,
        "list_workouts",
        {"from_date": "2026-11-30", "to": "2026-11-30", "limit": 10},
    )
    assert len(listing_alt["items"]) == 1

    card = call_tool(client, token, "get_exercise", {"name": "Жим штанги лёжа"})
    assert card["exercise"]["pr"] == 80
    assert card["exercise"]["e1rm"] > 90

    # Ownership.
    foreign = call_tool_error(client, other_token, "get_workout", {"id": workout_id})
    assert foreign["error"]["code"] == "WORKOUT_NOT_FOUND"
    assert call_tool(client, other_token, "list_workouts")["items"] == []

    # append_sets + idempotent replay.
    appended = call_tool(
        client,
        token,
        "append_sets",
        {
            "request_id": "test-append-1",
            "workout_id": workout_id,
            "exercise": "ds-0025",
            "sets": [{"weight": 65, "reps": 5}, {"weight": 70, "reps": 3}],
        },
    )
    assert appended["ok"] is True and appended["duplicate"] is False
    assert len(appended["workout"]["exercises"][0]["sets"]) == 4
    append_replay = call_tool(
        client,
        token,
        "append_sets",
        {
            "request_id": "test-append-1",
            "workout_id": workout_id,
            "exercise": "ds-0025",
            "sets": [{"weight": 1, "reps": 1}],
        },
    )
    assert append_replay["duplicate"] is True
    assert len(append_replay["workout"]["exercises"][0]["sets"]) == 4

    append_audit = McpAudit.objects.get(
        user_id=user.id, tool="append_sets", result_summary="workout " + workout_id
    )
    assert append_audit.client_id == "client_gymlog_agent"
    assert json.loads(append_audit.args_json)["request_id"] == "test-append-1"
    assert "Bearer" not in append_audit.args_json
    assert json.loads(append_audit.before_json)["kind"] == "workout"
    assert len(json.loads(append_audit.before_json)["workout"]["exercises"][0]["sets"]) == 2
    assert len(json.loads(append_audit.after_json)["workout"]["exercises"][0]["sets"]) == 4

    sets = call_tool(client, token, "get_workout", {"id": workout_id})["workout"][
        "exercises"
    ][0]["sets"]
    set_id = sets[2]["id"]

    # Failed write does not burn its request_id (transaction rollback).
    failed_update = call_tool_error(
        client,
        token,
        "update_set",
        {"request_id": "test-update-set-1", "set_id": set_id, "weight": 999, "reps": 5},
    )
    assert failed_update["error"]["code"] == "INVALID_INPUT"
    assert not IdempotencyKey.objects.filter(
        user_id=user.id, request_id="test-update-set-1"
    ).exists()
    updated = call_tool(
        client,
        token,
        "update_set",
        {"request_id": "test-update-set-1", "set_id": set_id, "weight": 67.5, "reps": 6},
    )
    assert updated["ok"] is True and updated["set"]["weight"] == 67.5
    assert updated["set"]["reps"] == 6
    assert updated["before"] == {"weight": 65, "reps": 5}
    update_audit = McpAudit.objects.get(user_id=user.id, tool="update_set")
    assert json.loads(update_audit.before_json)["set"]["weight"] == 65
    assert json.loads(update_audit.after_json)["set"]["weight"] == 67.5

    # delete_set and undo restores the soft-deleted set.
    deleted = call_tool(
        client, token, "delete_set", {"request_id": "test-delete-set-1", "set_id": set_id}
    )
    assert deleted["ok"] is True and deleted["deleted_set_id"] == set_id
    remaining_sets = call_tool(client, token, "get_workout", {"id": workout_id})[
        "workout"
    ]["exercises"][0]["sets"]
    assert len(remaining_sets) == 3 and all(s["id"] != set_id for s in remaining_sets)

    undone_set = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-set-1"}
    )
    assert undone_set["ok"] is True
    assert undone_set["undone_tool"] == "delete_set"
    assert undone_set["kind"] == "set"
    restored_set = next(
        s
        for s in call_tool(client, token, "get_workout", {"id": workout_id})["workout"][
            "exercises"
        ][0]["sets"]
        if s["id"] == set_id
    )
    assert restored_set["deletedAt"] is None
    assert restored_set["weight"] == 67.5 and restored_set["reps"] == 6
    delete_audit = McpAudit.objects.filter(
        user_id=user.id, tool="delete_set"
    ).first()
    assert delete_audit.result_summary == "undone"
    assert json.loads(delete_audit.args_json)["set_id"] == set_id
    assert McpAudit.objects.filter(
        user_id=user.id, tool="undo_last_change", result_summary="undone"
    ).exists()

    # Idempotent retry of undo does not move further back.
    undo_replay = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-set-1"}
    )
    assert undo_replay["duplicate"] is True
    assert undo_replay["undone_tool"] == "delete_set"

    # Next undo rolls back update_set, then append_sets, then log_workout (hard delete).
    undone_update = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-update-1"}
    )
    assert undone_update["undone_tool"] == "update_set"
    updated_back = next(
        s
        for s in call_tool(client, token, "get_workout", {"id": workout_id})["workout"][
            "exercises"
        ][0]["sets"]
        if s["id"] == set_id
    )
    assert updated_back["weight"] == 65 and updated_back["reps"] == 5

    undone_append = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-append-1"}
    )
    assert undone_append["undone_tool"] == "append_sets"
    sets_after_append_undo = call_tool(
        client, token, "get_workout", {"id": workout_id}
    )["workout"]["exercises"][0]["sets"]
    assert len(sets_after_append_undo) == 2

    undone_log = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-log-1"}
    )
    assert undone_log["undone_tool"] == "log_workout"
    assert undone_log["kind"] == "workout"
    gone = call_tool_error(client, token, "get_workout", {"id": workout_id})
    assert gone["error"]["code"] == "WORKOUT_NOT_FOUND"

    nothing = call_tool_error(
        client, token, "undo_last_change", {"request_id": "undo-none-1"}
    )
    assert nothing["error"]["code"] == "NOT_FOUND"


def test_idempotency_pending_stale_recovery():
    user = make_user("pending")
    token = make_token(user)
    client = Client()
    IdempotencyKey.objects.create(
        user=user,
        request_id="stale-log",
        tool="log_workout",
        response_json="__pending__",
        created_at=now_ms(),
    )
    in_progress = call_tool_error(
        client,
        token,
        "log_workout",
        {
            "request_id": "stale-log",
            "date": "2026-12-03",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    assert in_progress["error"]["code"] == "DUPLICATE_REQUEST_IN_PROGRESS"
    IdempotencyKey.objects.filter(user=user, request_id="stale-log").update(
        created_at=now_ms() - 70_000
    )
    recovered = call_tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "stale-log",
            "date": "2026-12-03",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    assert recovered["ok"] is True and recovered["duplicate"] is False
    assert Workout.objects.filter(user_id=user.id).count() == 1


def test_confirm_flow_binding_expiry_foreign_and_undo():
    user = make_user("confirm")
    other = make_user("confirm-other")
    token = make_token(user)
    other_token = make_token(other)
    client = Client()

    def log(request_id: str, date: str) -> str:
        result = call_tool(
            client,
            token,
            "log_workout",
            {
                "request_id": request_id,
                "date": date,
                "exercises": [
                    {"exercise": "ds-0025", "sets": [{"weight": 70, "reps": 5}]}
                ],
            },
        )
        return result["workout"]["workout"]["id"]

    wid1 = log("conf-log-1", "2026-11-18")
    wid2 = log("conf-log-2", "2026-11-19")

    preview = call_tool(
        client,
        token,
        "delete_workout",
        {"request_id": "delete-preview-1", "workout_id": wid1},
    )
    assert preview["requires_confirmation"] is True
    assert preview["preview"]["workout"]["id"] == wid1
    assert preview["confirm_token"]
    assert preview["expires_at"] > now_ms()
    assert preview["hint"] == (
        "Show the preview to the user. To proceed, call delete_workout with confirm_token."
    )
    assert call_tool(client, token, "get_workout", {"id": wid1})["ok"] is True

    # Token bound to workout 1 cannot delete workout 2; rollback keeps token usable.
    wrong_workout = call_tool_error(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-wrong-1",
            "workout_id": wid2,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert wrong_workout["error"]["code"] == "CONFIRM_INVALID"
    assert wrong_workout["error"]["message"] == "The token was issued for a different workout."
    token_row = PendingAction.objects.get(id=preview["confirm_token"])
    assert token_row.consumed_at is None

    # Foreign user cannot use the token.
    foreign_token = call_tool_error(
        client,
        other_token,
        "delete_workout",
        {
            "request_id": "delete-foreign-1",
            "workout_id": wid1,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert foreign_token["error"]["code"] == "CONFIRM_INVALID"
    assert foreign_token["error"]["message"] == "The confirmation token is invalid."

    deleted = call_tool(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-exec-1",
            "workout_id": wid1,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert deleted["ok"] is True
    assert deleted["requires_confirmation"] is False
    assert deleted["deleted_workout_id"] == wid1
    assert deleted["workout"]["workout"]["deletedAt"] is not None
    assert call_tool_error(client, token, "get_workout", {"id": wid1})["error"]["code"] == "WORKOUT_NOT_FOUND"
    delete_audit = McpAudit.objects.filter(
        user_id=user.id, tool="delete_workout"
    ).first()
    assert delete_audit is not None
    assert preview["confirm_token"] not in delete_audit.args_json
    assert "confirm_token" not in json.loads(delete_audit.args_json)

    reuse = call_tool_error(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-reuse-1",
            "workout_id": wid1,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert reuse["error"]["code"] == "CONFIRM_INVALID"
    assert reuse["error"]["message"] == "The confirmation token has already been used."

    # Expired token is rejected, a second preview yields a fresh token.
    preview2 = call_tool(
        client,
        token,
        "delete_workout",
        {"request_id": "delete-preview-2", "workout_id": wid2},
    )
    PendingAction.objects.filter(id=preview2["confirm_token"]).update(expires_at=1)
    expired = call_tool_error(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-expired-1",
            "workout_id": wid2,
            "confirm_token": preview2["confirm_token"],
        },
    )
    assert expired["error"]["code"] == "CONFIRM_EXPIRED"
    assert expired["error"]["message"] == "The confirmation token has expired (TTL 5 minutes)."
    preview3 = call_tool(
        client,
        token,
        "delete_workout",
        {"request_id": "delete-preview-3", "workout_id": wid2},
    )
    deleted2 = call_tool(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-exec-2",
            "workout_id": wid2,
            "confirm_token": preview3["confirm_token"],
        },
    )
    assert deleted2["ok"] is True

    # Undo restores soft-deleted workout.
    undone = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-delete-workout-1"}
    )
    assert undone["ok"] is True and undone["undone_tool"] == "delete_workout"
    assert undone["kind"] == "workout"
    restored = call_tool(client, token, "get_workout", {"id": wid2})
    assert restored["ok"] is True
    assert restored["workout"]["workout"]["deletedAt"] is None

    # Wrong action token (delete_meal token used for delete_workout).
    curd = call_tool(
        client,
        token,
        "create_food_item",
        {"request_id": "conf-food-1", "name": "Творог", "default_unit": "g"},
    )
    food_id = curd["food_item"]["id"]
    meal = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "conf-meal-1",
            "date": "2026-12-01",
            "meal_type": "breakfast",
            "items": [{"food_item": food_id, "amount": 100}],
        },
    )
    meal_id = meal["meal"]["meal"]["id"]
    meal_preview = call_tool(
        client,
        token,
        "delete_meal",
        {"request_id": "meal-preview-wrong", "meal_id": meal_id},
    )
    wrong_action = call_tool_error(
        client,
        token,
        "delete_workout",
        {
            "request_id": "delete-wrong-action",
            "workout_id": wid2,
            "confirm_token": meal_preview["confirm_token"],
        },
    )
    assert wrong_action["error"]["code"] == "CONFIRM_INVALID"
    assert wrong_action["error"]["message"] == "The confirmation token is invalid."


def test_profile_custom_exercise_and_update_set_undo():
    user = make_user("profile")
    token = make_token(user)
    client = Client()

    # Profile undo restores the defaults captured before the update.
    profile = call_tool(
        client,
        token,
        "set_profile",
        {
            "request_id": "mcp-profile-1",
            "experience": "advanced",
            "mode": "maintain",
            "days_per_week": 5,
            "focus_groups": ["chest", "back"],
            "timezone": "UTC",
        },
    )
    assert profile["ok"] is True
    assert profile["profile"]["experience"] == "advanced"
    assert profile["profile"]["mode"] == "maintain"
    assert profile["profile"]["daysPerWeek"] == 5
    assert profile["profile"]["focusGroups"] == ["chest", "back"]
    context = call_tool(client, token, "get_context")
    assert context["profile"]["timezone"] == "UTC"
    assert context["profile"]["focus_groups"] == ["chest", "back"]

    bad_profile = call_tool_error(
        client,
        token,
        "set_profile",
        {"request_id": "mcp-profile-bad", "days_per_week": 9},
    )
    assert bad_profile["error"]["code"] == "INVALID_INPUT"

    undone_profile = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-profile-1"}
    )
    assert undone_profile["ok"] is True
    assert undone_profile["undone_tool"] == "set_profile"
    assert undone_profile["kind"] == "profile"
    context2 = call_tool(client, token, "get_context")
    assert context2["profile"]["timezone"] == "Europe/Moscow"
    assert context2["profile"]["experience"] == "intermediate"
    assert context2["profile"]["mode"] == "growth"
    assert context2["profile"]["days_per_week"] == 4
    assert context2["profile"]["focus_groups"] == []

    # Custom exercise creation and undo.
    custom = call_tool(
        client,
        token,
        "create_custom_exercise",
        {
            "request_id": "mcp-custom-1",
            "name": "MCP Press",
            "name_ru": "МСП жим",
            "muscle_group": "Грудь",
            "equipment": "Штанга",
            "category": "chest",
            "target": "pectorals",
            "instructions": ["step one"],
        },
    )
    assert custom["ok"] is True
    custom_id = custom["exercise"]["id"]
    assert custom_id
    card = call_tool(client, token, "get_exercise", {"exercise_id": custom_id})
    assert card["exercise"]["name_en"] == "MCP Press"
    assert card["exercise"]["instructions_ru"] == ["step one"]
    custom_audit = McpAudit.objects.get(
        user_id=user.id, tool="create_custom_exercise"
    )
    assert json.loads(custom_audit.after_json) == {
        "kind": "exercise",
        "exerciseId": custom_id,
    }
    undone_custom = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-custom-1"}
    )
    assert undone_custom["ok"] is True
    assert undone_custom["undone_tool"] == "create_custom_exercise"
    gone = call_tool_error(client, token, "get_exercise", {"exercise_id": custom_id})
    assert gone["ok"] is False

    # update_set undo restores weight/reps.
    logged = call_tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "profile-log-1",
            "date": "2026-12-03",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 60, "reps": 5}]}
            ],
        },
    )
    wid = logged["workout"]["workout"]["id"]
    set_id = logged["workout"]["exercises"][0]["sets"][0]["id"]
    call_tool(
        client,
        token,
        "update_set",
        {"request_id": "profile-set-update", "set_id": set_id, "weight": 62.5, "reps": 8},
    )
    undone_update = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-set-update-1"}
    )
    assert undone_update["undone_tool"] == "update_set"
    set_after = call_tool(client, token, "get_workout", {"id": wid})["workout"][
        "exercises"
    ][0]["sets"][0]
    assert set_after["weight"] == 60 and set_after["reps"] == 5


def test_nutrition_tools_macros_confirm_and_undo():
    user = make_user("nutrition")
    other = make_user("nutrition-other")
    token = make_token(user)
    read_only = make_token(user, [READ_SCOPE])
    other_token = make_token(other)
    client = Client()

    # Validation errors are not cached and can reuse the request_id.
    bad_calories = call_tool_error(
        client,
        token,
        "create_food_item",
        {
            "request_id": "food-curd-1",
            "name": "Творог",
            "default_unit": "g",
            "calories": -1,
        },
    )
    assert bad_calories["error"]["code"] == "INVALID_INPUT"
    curd = call_tool(
        client,
        token,
        "create_food_item",
        {
            "request_id": "food-curd-1",
            "name": "Творог",
            "default_unit": "g",
            "calories": 121,
            "protein": 18,
            "fat": 5,
            "carbs": 3,
        },
    )
    assert curd["ok"] is True and curd["duplicate"] is False
    assert curd["food_item"]["calories"] == 121
    assert curd["food_item"]["protein"] == 18
    curd_id = curd["food_item"]["id"]

    replay = call_tool(
        client,
        token,
        "create_food_item",
        {"request_id": "food-curd-1", "name": "Другое", "default_unit": "g"},
    )
    assert replay["duplicate"] is True
    assert replay["food_item"]["id"] == curd_id
    assert FoodItem.objects.filter(owner_id=user.id).count() == 1

    duplicate = call_tool_error(
        client,
        token,
        "create_food_item",
        {"request_id": "food-curd-2", "name": "  творог ", "default_unit": "g"},
    )
    assert duplicate["error"]["code"] == "FOOD_ITEM_EXISTS"
    assert duplicate["candidates"][0]["id"] == curd_id

    for rid, field, value in (
        ("macro-bad-1", "protein", -1),
        ("macro-bad-2", "fat", 1001),
        ("macro-bad-3", "carbs", "ten"),
    ):
        bad = call_tool_error(
            client,
            token,
            "create_food_item",
            {
                "request_id": rid,
                "name": "Ошибка " + rid,
                "default_unit": "g",
                field: value,
            },
        )
        assert bad["error"]["code"] == "INVALID_INPUT", (field, bad)

    egg = call_tool(
        client,
        token,
        "create_food_item",
        {
            "request_id": "food-egg-1",
            "name": "Яйцо",
            "default_unit": "pcs",
            "calories": 70,
        },
    )
    egg_id = egg["food_item"]["id"]
    milk = call_tool(
        client,
        token,
        "create_food_item",
        {
            "request_id": "food-milk-1",
            "name": "Молоко",
            "default_unit": "ml",
            "calories": 60,
        },
    )
    milk_id = milk["food_item"]["id"]

    searched = call_tool(client, token, "search_food_items", {"query": "твор"})
    assert searched["ok"] is True and len(searched["items"]) == 1
    assert searched["items"][0]["calories"] == 121
    searched_all = call_tool(client, token, "search_food_items")
    assert len(searched_all["items"]) == 3

    meal = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "meal-1",
            "date": "2026-12-01",
            "time": "08:30",
            "meal_type": "breakfast",
            "note": "Дома",
            "items": [
                {"food_item": "творог", "amount": 150},
                {"food_item": egg_id, "amount": 2, "unit": "pcs"},
            ],
        },
    )
    assert meal["ok"] is True and meal["duplicate"] is False
    meal_bundle = meal["meal"]
    meal_id = meal_bundle["meal"]["id"]
    assert meal_bundle["calories"] == 321.5
    assert meal_bundle["calories_complete"] is True
    assert meal_bundle["protein"] == 27
    assert meal_bundle["protein_complete"] is False
    assert len(meal_bundle["items"]) == 2
    curd_item_id = next(
        item["id"]
        for item in meal_bundle["items"]
        if item["foodItem"]["id"] == curd_id
    )
    curd_item = next(
        item for item in meal_bundle["items"] if item["id"] == curd_item_id
    )
    assert curd_item["amount"] == 150 and curd_item["unit"] == "g"
    assert curd_item["calories"] == 181.5

    meal_replay = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "meal-1",
            "date": "2026-12-02",
            "meal_type": "snack",
            "items": [{"food_item": curd_id, "amount": 1}],
        },
    )
    assert meal_replay["duplicate"] is True
    assert meal_replay["meal"]["meal"]["id"] == meal_id
    assert Meal.objects.filter(owner_id=user.id).count() == 1

    unknown_food = call_tool_error(
        client,
        token,
        "log_meal",
        {
            "request_id": "meal-unknown",
            "meal_type": "snack",
            "items": [{"food_item": "Неизвестный продукт", "amount": 1}],
        },
    )
    assert unknown_food["error"]["code"] == "FOOD_ITEM_NOT_FOUND"

    updated = call_tool(
        client,
        token,
        "update_meal",
        {
            "request_id": "meal-update-1",
            "meal_id": meal_id,
            "note": "Обновлено",
            "items": [
                {"id": curd_item_id, "food_item": curd_id, "amount": 200, "unit": "g"},
                {"food_item": "Молоко", "amount": 250},
            ],
        },
    )
    assert updated["ok"] is True
    assert updated["meal"]["meal"]["note"] == "Обновлено"
    assert updated["meal"]["calories"] == 392
    assert len(updated["meal"]["items"]) == 2
    assert any(
        item["id"] == curd_item_id and item["amount"] == 200
        for item in updated["meal"]["items"]
    )

    renamed = call_tool(
        client,
        token,
        "update_food_item",
        {
            "request_id": "food-rename-1",
            "food_item_id": curd_id,
            "name": "Творог 5%",
            "calories": 130,
            "protein": 22,
            "fat": None,
        },
    )
    assert renamed["ok"] is True
    assert renamed["food_item"]["calories"] == 130
    assert renamed["food_item"]["protein"] == 22
    assert renamed["food_item"]["fat"] is None
    got = call_tool(client, token, "get_meal", {"meal_id": meal_id})
    assert "Творог 5%" in json.dumps(got["meal"], ensure_ascii=False)
    assert got["meal"]["calories"] == 410
    searched2 = call_tool(client, token, "search_food_items", {"query": "творог"})
    assert searched2["items"][0]["calories"] == 130
    cleared = call_tool(
        client,
        token,
        "update_food_item",
        {"request_id": "food-clear-cal-1", "food_item_id": curd_id, "calories": None},
    )
    assert cleared["food_item"]["calories"] is None
    restored_cal = call_tool(
        client,
        token,
        "update_food_item",
        {
            "request_id": "food-restore-cal-1",
            "food_item_id": curd_id,
            "calories": 130,
        },
    )
    assert restored_cal["food_item"]["calories"] == 130

    # Undo update_food_item restores previous nutrients/name.
    undone_food_update = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-food-update-1"}
    )
    assert undone_food_update["undone_tool"] == "update_food_item"
    food_now = nutrition_services.food_item_snapshot(user, curd_id)["foodItem"]
    assert food_now["calories"] is None
    # Redo calories 130 for later assertions
    call_tool(
        client,
        token,
        "update_food_item",
        {"request_id": "food-restore-cal-2", "food_item_id": curd_id, "calories": 130},
    )

    # Delete food preview/confirm; past meals keep name; deleted is refused.
    preview = call_tool(
        client,
        token,
        "delete_food_item",
        {"request_id": "food-delete-preview", "food_item_id": milk_id},
    )
    assert preview["requires_confirmation"] is True
    assert preview["usage_count"] == 1
    assert preview["preview"]["foodItem"]["name"] == "Молоко"
    deleted_food = call_tool(
        client,
        token,
        "delete_food_item",
        {
            "request_id": "food-delete-exec",
            "food_item_id": milk_id,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert deleted_food["ok"] is True and deleted_food["deleted"] is True
    assert call_tool(client, token, "search_food_items", {"query": "молоко"})["items"] == []
    past_meal = call_tool(client, token, "get_meal", {"meal_id": meal_id})
    assert "Молоко" in json.dumps(past_meal["meal"], ensure_ascii=False)
    refused = call_tool_error(
        client,
        token,
        "log_meal",
        {
            "request_id": "meal-deleted-food",
            "meal_type": "snack",
            "items": [{"food_item": milk_id, "amount": 100}],
        },
    )
    assert refused["error"]["code"] == "FOOD_ITEM_NOT_FOUND"

    undone_delete = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-food-delete"}
    )
    assert undone_delete["undone_tool"] == "delete_food_item"
    restored_log = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "meal-with-restored",
            "date": "2026-12-02",
            "meal_type": "snack",
            "items": [{"food_item": milk_id, "amount": 100}],
        },
    )
    assert restored_log["ok"] is True
    second_meal_id = restored_log["meal"]["meal"]["id"]

    listed = call_tool(
        client,
        token,
        "list_meals",
        {"from": "2026-12-01", "to": "2026-12-02"},
    )
    assert listed["ok"] is True and len(listed["items"]) == 2
    assert all("calories_complete" in item for item in listed["items"])

    del_preview = call_tool(
        client,
        token,
        "delete_meal",
        {"request_id": "meal-delete-preview", "meal_id": second_meal_id},
    )
    assert del_preview["requires_confirmation"] is True
    assert del_preview["preview"]["meal"]["id"] == second_meal_id
    deleted_meal = call_tool(
        client,
        token,
        "delete_meal",
        {
            "request_id": "meal-delete-exec",
            "meal_id": second_meal_id,
            "confirm_token": del_preview["confirm_token"],
        },
    )
    assert deleted_meal["ok"] is True
    assert deleted_meal["requires_confirmation"] is False
    assert deleted_meal["deleted_meal_id"] == second_meal_id
    assert (
        call_tool_error(client, token, "get_meal", {"meal_id": second_meal_id})["error"][
            "code"
        ]
        == "MEAL_NOT_FOUND"
    )
    undone_meal = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-meal-delete"}
    )
    assert undone_meal["undone_tool"] == "delete_meal"
    assert call_tool(client, token, "get_meal", {"meal_id": second_meal_id})["ok"] is True

    # Undo log_meal hard-deletes a created meal; undo create_food_item removes an unused item.
    temp_meal = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "temp-meal-1",
            "date": "2026-12-04",
            "meal_type": "lunch",
            "items": [{"food_item": curd_id, "amount": 50}],
        },
    )
    temp_meal_id = temp_meal["meal"]["meal"]["id"]
    undone_meal_create = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-meal-create"}
    )
    assert undone_meal_create["undone_tool"] == "log_meal"
    assert (
        call_tool_error(client, token, "get_meal", {"meal_id": temp_meal_id})["error"][
            "code"
        ]
        == "MEAL_NOT_FOUND"
    )
    temp_food = call_tool(
        client,
        token,
        "create_food_item",
        {"request_id": "temp-food-1", "name": "Кабачок", "default_unit": "g"},
    )
    temp_food_id = temp_food["food_item"]["id"]
    undone_food_create = call_tool(
        client, token, "undo_last_change", {"request_id": "undo-food-create"}
    )
    assert undone_food_create["undone_tool"] == "create_food_item"
    assert not FoodItem.objects.filter(id=temp_food_id).exists()

    # Ownership and read-only write scope.
    assert (
        call_tool_error(client, other_token, "get_meal", {"meal_id": meal_id})["error"][
            "code"
        ]
        == "MEAL_NOT_FOUND"
    )
    assert (
        call_tool_error(
            client,
            other_token,
            "update_food_item",
            {"request_id": "foreign-food", "food_item_id": curd_id, "name": "X"},
        )["error"]["code"]
        == "FOOD_ITEM_NOT_FOUND"
    )
    forbidden = raw_post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "log_meal",
                "arguments": {
                    "request_id": "ro-meal",
                    "meal_type": "snack",
                    "items": [{"food_item": curd_id, "amount": 1}],
                },
            },
        },
        read_only,
    )
    assert forbidden.status_code == 403
    assert "insufficient_scope" in forbidden.content.decode()

    # Audit snapshots for nutrition writes exist and contain no bearer tokens.
    meal_audit = McpAudit.objects.filter(user_id=user.id, tool="log_meal").first()
    assert meal_audit is not None
    assert meal_audit.after_json and json.loads(meal_audit.after_json)["kind"] == "meal"
    assert "Bearer" not in meal_audit.args_json
    food_audit = McpAudit.objects.filter(
        user_id=user.id, tool="create_food_item", result_summary="food_item " + curd_id
    ).first()
    assert food_audit is not None
    assert json.loads(food_audit.after_json)["foodItem"]["name"] == "Творог"


def test_ownership_and_negative_cases():
    owner = make_user("owner")
    intruder = make_user("intruder")
    owner_token = make_token(owner)
    intruder_token = make_token(intruder)
    client = Client()

    ambiguous = call_tool_error(
        client,
        owner_token,
        "log_workout",
        {
            "request_id": "ambiguous-1",
            "exercises": [
                {"exercise": "Жим", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    assert ambiguous["error"]["code"] == "AMBIGUOUS_EXERCISE"
    assert len(ambiguous["candidates"]) > 1

    created = call_tool(
        client,
        owner_token,
        "log_workout",
        {
            "request_id": "foreign-owner-1",
            "date": "2026-11-19",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    wid = created["workout"]["workout"]["id"]
    set_id = created["workout"]["exercises"][0]["sets"][0]["id"]

    for tool, args, code in (
        ("get_workout", {"id": wid}, "WORKOUT_NOT_FOUND"),
        (
            "append_sets",
            {
                "request_id": "foreign-append",
                "workout_id": wid,
                "exercise": "ds-0025",
                "sets": [{"weight": 10, "reps": 5}],
            },
            "WORKOUT_NOT_FOUND",
        ),
        (
            "update_set",
            {"request_id": "foreign-set-up", "set_id": set_id, "weight": 10},
            "SET_NOT_FOUND",
        ),
        (
            "delete_set",
            {"request_id": "foreign-set-del", "set_id": set_id},
            "SET_NOT_FOUND",
        ),
        (
            "delete_workout",
            {"request_id": "foreign-del-preview", "workout_id": wid},
            "WORKOUT_NOT_FOUND",
        ),
    ):
        result = call_tool_error(client, intruder_token, tool, args)
        assert result["error"]["code"] == code, (tool, result)

    food = call_tool(
        client,
        owner_token,
        "create_food_item",
        {"request_id": "owner-food", "name": "Рис", "default_unit": "g", "calories": 130},
    )
    food_id = food["food_item"]["id"]
    meal = call_tool(
        client,
        owner_token,
        "log_meal",
        {
            "request_id": "owner-meal",
            "date": "2026-12-01",
            "meal_type": "lunch",
            "items": [{"food_item": food_id, "amount": 100}],
        },
    )
    meal_id = meal["meal"]["meal"]["id"]
    for tool, args, code in (
        ("get_meal", {"meal_id": meal_id}, "MEAL_NOT_FOUND"),
        (
            "update_meal",
            {"request_id": "foreign-meal-update", "meal_id": meal_id, "note": "x"},
            "MEAL_NOT_FOUND",
        ),
        (
            "delete_meal",
            {"request_id": "foreign-meal-delete", "meal_id": meal_id},
            "MEAL_NOT_FOUND",
        ),
        (
            "delete_food_item",
            {"request_id": "foreign-food-delete", "food_item_id": food_id},
            "FOOD_ITEM_NOT_FOUND",
        ),
        (
            "update_food_item",
            {"request_id": "foreign-food-update", "food_item_id": food_id, "name": "X"},
            "FOOD_ITEM_NOT_FOUND",
        ),
    ):
        result = call_tool_error(client, intruder_token, tool, args)
        assert result["error"]["code"] == code, (tool, result)

    assert call_tool(client, intruder_token, "search_food_items")["items"] == []
    assert call_tool(client, intruder_token, "list_meals")["items"] == []
    # Owner data stays intact after all foreign attempts.
    assert call_tool(client, owner_token, "get_meal", {"meal_id": meal_id})["ok"] is True
    assert call_tool(client, owner_token, "get_workout", {"id": wid})["ok"] is True


def test_meal_update_undo_and_confirm_token_binding():
    user = make_user("meal-undo")
    token = make_token(user)
    client = Client()
    food_a = call_tool(
        client,
        token,
        "create_food_item",
        {"request_id": "mu-food-a", "name": "Гречка", "default_unit": "g", "calories": 100},
    )["food_item"]["id"]
    food_b = call_tool(
        client,
        token,
        "create_food_item",
        {"request_id": "mu-food-b", "name": "Курица", "default_unit": "g", "calories": 200},
    )["food_item"]["id"]
    meal = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "mu-meal-1",
            "date": "2026-12-06",
            "meal_type": "lunch",
            "note": "original",
            "items": [{"food_item": food_a, "amount": 100}],
        },
    )["meal"]
    meal_id = meal["meal"]["id"]
    item_id = meal["items"][0]["id"]

    updated = call_tool(
        client,
        token,
        "update_meal",
        {
            "request_id": "mu-meal-update",
            "meal_id": meal_id,
            "note": "changed",
            "items": [
                {"id": item_id, "food_item": food_a, "amount": 150},
                {"food_item": food_b, "amount": 50},
            ],
        },
    )
    assert updated["meal"]["calories"] == 250
    assert len(updated["meal"]["items"]) == 2
    update_audit = McpAudit.objects.filter(user_id=user.id, tool="update_meal").first()
    assert json.loads(update_audit.before_json)["kind"] == "meal"
    assert len(json.loads(update_audit.before_json)["items"]) == 1
    assert json.loads(update_audit.after_json)["meal"]["note"] == "changed"

    undone = call_tool(
        client, token, "undo_last_change", {"request_id": "mu-undo-update"}
    )
    assert undone["undone_tool"] == "update_meal"
    restored = call_tool(client, token, "get_meal", {"meal_id": meal_id})["meal"]
    assert restored["meal"]["note"] == "original"
    assert restored["calories"] == 100
    assert len(restored["items"]) == 1
    assert restored["items"][0]["id"] == item_id
    assert restored["items"][0]["amount"] == 100

    # delete_meal token bound to the meal.
    second = call_tool(
        client,
        token,
        "log_meal",
        {
            "request_id": "mu-meal-2",
            "date": "2026-12-06",
            "meal_type": "dinner",
            "items": [{"food_item": food_b, "amount": 100}],
        },
    )["meal"]
    second_id = second["meal"]["id"]
    preview = call_tool(
        client, token, "delete_meal", {"request_id": "mu-preview", "meal_id": meal_id}
    )
    wrong_meal = call_tool_error(
        client,
        token,
        "delete_meal",
        {
            "request_id": "mu-delete-wrong",
            "meal_id": second_id,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert wrong_meal["error"]["code"] == "CONFIRM_INVALID"
    assert wrong_meal["error"]["message"] == "The token was issued for a different meal."
    assert PendingAction.objects.get(id=preview["confirm_token"]).consumed_at is None
    deleted = call_tool(
        client,
        token,
        "delete_meal",
        {
            "request_id": "mu-delete-right",
            "meal_id": meal_id,
            "confirm_token": preview["confirm_token"],
        },
    )
    assert deleted["ok"] is True

    # delete_food_item token bound to the food item.
    food_preview = call_tool(
        client,
        token,
        "delete_food_item",
        {"request_id": "mu-food-preview", "food_item_id": food_a},
    )
    wrong_food = call_tool_error(
        client,
        token,
        "delete_food_item",
        {
            "request_id": "mu-food-delete-wrong",
            "food_item_id": food_b,
            "confirm_token": food_preview["confirm_token"],
        },
    )
    assert wrong_food["error"]["code"] == "CONFIRM_INVALID"
    assert (
        wrong_food["error"]["message"]
        == "The token was issued for a different food item."
    )
    assert (
        PendingAction.objects.get(id=food_preview["confirm_token"]).consumed_at is None
    )
    deleted_food = call_tool(
        client,
        token,
        "delete_food_item",
        {
            "request_id": "mu-food-delete-right",
            "food_item_id": food_a,
            "confirm_token": food_preview["confirm_token"],
        },
    )
    assert deleted_food["ok"] is True


def test_account_cleanup_and_mcp_cleanup():
    user = make_user("cleanup")
    token = make_token(user)
    client = Client()
    created = call_tool(
        client,
        token,
        "log_workout",
        {
            "request_id": "cleanup-log-1",
            "date": "2026-12-03",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 50, "reps": 5}]}
            ],
        },
    )
    wid = created["workout"]["workout"]["id"]
    call_tool(
        client,
        token,
        "delete_workout",
        {"request_id": "cleanup-preview-1", "workout_id": wid},
    )
    assert IdempotencyKey.objects.filter(user_id=user.id).exists()
    assert PendingAction.objects.filter(user_id=user.id).exists()
    assert McpAudit.objects.filter(user_id=user.id).exists()
    counts = cleanup_user_mcp_data(user.id)
    assert counts["idempotency_keys"] >= 1
    assert counts["pending_actions"] >= 1
    assert counts["mcp_audit"] >= 1
    assert not IdempotencyKey.objects.filter(user_id=user.id).exists()
    assert not PendingAction.objects.filter(user_id=user.id).exists()
    assert not McpAudit.objects.filter(user_id=user.id).exists()

    # Full account deletion also cleans MCP rows (hook / cascade).
    call_tool(
        client,
        token,
        "create_food_item",
        {"request_id": "cleanup-food-1", "name": "Очистка", "default_unit": "g"},
    )
    assert IdempotencyKey.objects.filter(user_id=user.id).exists()
    assert McpAudit.objects.filter(user_id=user.id).exists()
    account_services.delete_user_data(user.id, user.id)
    assert not User.objects.filter(id=user.id).exists()
    assert not IdempotencyKey.objects.filter(user_id=user.id).exists()
    assert not PendingAction.objects.filter(user_id=user.id).exists()
    assert not McpAudit.objects.filter(user_id=user.id).exists()
    assert not Workout.objects.filter(user_id=user.id).exists()


def test_protocol_robustness_limits_and_no_secret_leaks(monkeypatch):
    user = make_user("robust")
    token = make_token(user)
    client = Client()

    # Malformed tool name (unhashable JSON value) must not crash scope checking.
    bad_name = raw_post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": [], "arguments": {}},
        },
        token,
    )
    assert bad_name.status_code == 200
    assert bad_name.json()["error"]["code"] == -32602

    # JSON-RPC ids are string/number/null; objects/lists are invalid and never echoed.
    bad_id = raw_post(client, {"jsonrpc": "2.0", "id": {"x": 1}, "method": "ping"}, token)
    assert bad_id.status_code == 200
    assert bad_id.json() == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32600, "message": "Invalid Request"},
    }

    # Deeply nested JSON must never crash with a 500.
    deep = "[" * 3000 + "]" * 3000
    deep_resp = raw_post(client, deep, token)
    assert deep_resp.status_code in (200, 400)
    if deep_resp.status_code == 400:
        assert deep_resp.json()["error"]["code"] == -32700
    else:
        assert deep_resp.json()[0]["error"]["code"] == -32600

    # Oversized batches are rejected.
    batch = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(101)]
    batch_resp = raw_post(client, batch, token)
    assert batch_resp.status_code == 400
    assert batch_resp.json()["error"]["code"] == -32600

    # A tools/call notification without id must not execute side effects.
    before = Workout.objects.filter(user_id=user.id).count()
    notification = raw_post(
        client,
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "log_workout",
                "arguments": {
                    "request_id": "notification-write",
                    "date": "2026-12-01",
                    "exercises": [
                        {"exercise": "ds-0025", "sets": [{"weight": 10, "reps": 5}]}
                    ],
                },
            },
        },
        token,
    )
    assert notification.status_code == 202
    assert notification.content == b""
    assert Workout.objects.filter(user_id=user.id).count() == before
    assert not IdempotencyKey.objects.filter(
        user_id=user.id, request_id="notification-write"
    ).exists()

    # Overlong request_id / confirm_token are rejected cleanly.
    long_rid = call_tool_error(
        client,
        token,
        "log_workout",
        {
            "request_id": "x" * 256,
            "date": "2026-12-01",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 10, "reps": 5}]}
            ],
        },
    )
    assert long_rid["error"]["code"] == "INVALID_INPUT"
    assert not IdempotencyKey.objects.filter(
        user_id=user.id, request_id="x" * 256
    ).exists()
    long_confirm = call_tool_error(
        client,
        token,
        "delete_workout",
        {
            "request_id": "long-confirm",
            "workout_id": "missing",
            "confirm_token": "y" * 100,
        },
    )
    assert long_confirm["error"]["code"] == "CONFIRM_INVALID"

    # Unexpected internal exceptions must not leak their message to the client.
    from apps.training import services as training_services

    def boom(*args, **kwargs):
        raise RuntimeError("SECRET-DB-PASSWORD")

    monkeypatch.setattr(training_services, "get_context", boom)
    leaked = call_tool_error(client, token, "get_context")
    assert leaked["error"]["code"] == "INTERNAL"
    assert leaked["error"]["message"] == "Internal server error."
    assert "SECRET-DB-PASSWORD" not in json.dumps(leaked)


def test_idempotency_is_scoped_per_user_and_audit_sanitizes_snapshots():
    first_user = make_user("idem-a")
    second_user = make_user("idem-b")
    client = Client()
    args = {
        "request_id": "shared-request-id",
        "date": "2026-12-02",
        "exercises": [{"exercise": "ds-0025", "sets": [{"weight": 40, "reps": 5}]}],
    }
    first = call_tool(client, make_token(first_user), "log_workout", args)
    second = call_tool(client, make_token(second_user), "log_workout", args)
    assert first["duplicate"] is False and second["duplicate"] is False
    assert first["workout"]["workout"]["id"] != second["workout"]["workout"]["id"]

    from apps.mcp_api.services import record_mcp_audit

    audit_row = record_mcp_audit(
        first_user.id,
        "client",
        "test",
        {"password": "secret", "nested": {"token": "t", "ok": 1}},
        "summary",
        {"kind": "workout", "password": "secret", "nested": {"authorization": "x"}},
        {"kind": "workout", "token": "t", "safe": True},
    )
    args_json = json.loads(audit_row.args_json)
    before_json = json.loads(audit_row.before_json)
    after_json = json.loads(audit_row.after_json)
    assert "password" not in args_json
    assert "token" not in args_json["nested"]
    assert "password" not in before_json
    assert "authorization" not in before_json["nested"]
    assert "token" not in after_json
    assert after_json["safe"] is True


def test_undo_set_snapshot_cannot_touch_foreign_user_and_unknown_kind_errors():
    owner = make_user("undo-owner")
    intruder = make_user("undo-intruder")
    owner_token = make_token(owner)
    intruder_token = make_token(intruder)
    client = Client()
    created = call_tool(
        client,
        owner_token,
        "log_workout",
        {
            "request_id": "undo-foreign-log",
            "date": "2026-12-04",
            "exercises": [
                {"exercise": "ds-0025", "sets": [{"weight": 55, "reps": 5}]}
            ],
        },
    )
    workout_id = created["workout"]["workout"]["id"]
    set_id = created["workout"]["exercises"][0]["sets"][0]["id"]
    snapshot = training_services.set_snapshot(owner.id, set_id)
    snapshot["set"]["weight"] = 999.0
    from apps.mcp_api.services import record_mcp_audit

    record_mcp_audit(
        intruder.id,
        "client",
        "update_set",
        {"set_id": set_id},
        "set " + set_id,
        snapshot,
        snapshot,
    )
    blocked = call_tool_error(
        client,
        intruder_token,
        "undo_last_change",
        {"request_id": "undo-foreign-set"},
    )
    assert blocked["error"]["code"] == "NOT_FOUND"
    assert WorkoutSet.objects.get(pk=set_id).weight_kg == 55.0
    assert not McpAudit.objects.filter(
        user_id=intruder.id, tool="update_set", result_summary="undone"
    ).exists()

    # The underlying training helpers also enforce ownership when called with user_id.
    from apps.common.errors import ToolError

    with pytest.raises(ToolError):
        training_services.restore_set(snapshot, user_id=intruder.id)
    training_services.hard_delete_set(set_id, user_id=intruder.id)
    assert WorkoutSet.objects.filter(pk=set_id).exists()
    assert WorkoutSet.objects.get(pk=set_id).weight_kg == 55.0

    record_mcp_audit(
        intruder.id,
        "client",
        "mystery_tool",
        {},
        "mystery",
        {"kind": "mystery"},
        {"kind": "mystery"},
    )
    unknown = call_tool_error(
        client,
        intruder_token,
        "undo_last_change",
        {"request_id": "undo-unknown"},
    )
    assert unknown["error"]["code"] == "NOT_FOUND"
    assert not McpAudit.objects.filter(
        user_id=intruder.id, tool="mystery_tool", result_summary="undone"
    ).exists()


def test_mcp_rate_limit_per_user():
    from django.test import override_settings

    user = make_user("limited")
    other = make_user("limited-other")
    token = make_token(user)
    other_token = make_token(other)
    client = Client()
    with override_settings(
        MCP_RATE_LIMIT_PER_MINUTE=2, MCP_RATE_LIMIT_WINDOW_SECONDS=60
    ):
        for rpc_id in (1, 2):
            ok = raw_post(
                client, {"jsonrpc": "2.0", "id": rpc_id, "method": "ping"}, token
            )
            assert ok.status_code == 200
        limited = raw_post(
            client, {"jsonrpc": "2.0", "id": 3, "method": "ping"}, token
        )
        assert limited.status_code == 429
        assert int(limited["Retry-After"]) >= 1
        assert limited.json()["error"]["code"] == "RATE_LIMITED"
        # Quota is per user, not global.
        allowed = raw_post(
            client, {"jsonrpc": "2.0", "id": 1, "method": "ping"}, other_token
        )
        assert allowed.status_code == 200
