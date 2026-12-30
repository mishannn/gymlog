"""MCP tool catalog, schemas and dispatch (28 tools, Go-compatible)."""

from __future__ import annotations

import json
import math
from typing import Any

from apps.common.errors import ToolError
from apps.nutrition import services as nutrition_services
from apps.oauth.services import ScopeRead, ScopeWrite
from apps.training import services as training_services

from . import services as mcp_services


# ---------------------------------------------------------------------------
# Schema helpers


def prop(typ: str, desc: str = "") -> dict:
    item: dict[str, Any] = {"type": typ}
    if desc != "":
        item["description"] = desc
    return item


def schema_object(props: dict | None = None, required: tuple[str, ...] = ()) -> dict:
    if props is None:
        props = {}
    schema: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        schema["required"] = list(required)
    return schema


def set_input_schema() -> dict:
    return schema_object(
        {
            "weight": prop("number", "Weight in kg"),
            "reps": prop("integer", "Number of reps"),
        },
        ("weight", "reps"),
    )


def nutrition_nutrient_schema(description: str, maximum: int) -> dict:
    return {
        "type": ["number", "null"],
        "minimum": 0,
        "maximum": maximum,
        "description": description,
    }


def nutrition_macro_schema(name: str) -> dict:
    return nutrition_nutrient_schema(
        "Optional "
        + name
        + " in grams per 100 g or 100 ml for g/ml units, or grams per piece for pcs. Null clears it on update.",
        1000,
    )


def with_nutrition_schemas(fields: dict) -> dict:
    fields["calories"] = nutrition_nutrient_schema(
        "Optional calories: kcal per 100 g or 100 ml for g/ml units, or kcal per piece for pcs. Null clears it on update.",
        10000,
    )
    fields["protein"] = nutrition_macro_schema("protein")
    fields["fat"] = nutrition_macro_schema("fat")
    fields["carbs"] = nutrition_macro_schema("carbs")
    return fields


def nutrition_item_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "id": prop("string", "Existing meal item id when updating"),
            "food_item": prop("string", "Food item id or exact name"),
            "amount": {
                "type": "number",
                "exclusiveMinimum": 0,
                "maximum": 100000,
            },
            "unit": {"type": "string", "enum": ["g", "ml", "pcs"]},
        },
        "required": ["food_item", "amount"],
    }


def _spec(name: str, title: str, description: str, schema: dict) -> dict:
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": schema,
    }


CORE_TOOL_SPECS = [
    _spec(
        "get_exercise_facets",
        "Exercise vocabulary",
        "Return all muscle groups, equipment, categories and targets with exercise counts. Call this first if you do not know the ids for search_exercises.",
        schema_object(),
    ),
    _spec(
        "list_muscle_groups",
        "Muscle groups",
        "List the 11 canonical muscle groups. include_counts=true adds the exercise count.",
        schema_object({"include_counts": prop("boolean", "")}),
    ),
    _spec(
        "list_equipment",
        "Equipment",
        "List equipment with Russian labels. kind filters free_weight, machine, bodyweight, cardio, other.",
        schema_object(
            {
                "kind": {
                    "type": "string",
                    "enum": ["free_weight", "machine", "bodyweight", "cardio", "other"],
                }
            }
        ),
    ),
    _spec(
        "list_exercise_categories",
        "Exercise categories",
        "List the 10 dataset categories with Russian labels.",
        schema_object(),
    ),
    _spec(
        "search_exercises",
        "Search exercises",
        "Find exercises by name and/or filters. Filters accept an id or a Russian label. Call get_exercise_facets first if you do not know a group or equipment id.",
        schema_object(
            {
                "query": prop("string", ""),
                "muscle_group": prop("string", ""),
                "equipment": prop("string", ""),
                "category": prop("string", ""),
                "target": prop("string", ""),
                "include_secondary": prop("boolean", ""),
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            }
        ),
    ),
    _spec(
        "get_exercise",
        "Exercise card",
        "Full card: instructions, media, all groups, history, PR and e1RM. Use after search_exercises.",
        schema_object(
            {
                "exercise_id": prop("string", ""),
                "name": prop("string", ""),
            }
        ),
    ),
    _spec(
        "get_context",
        "User context",
        "Profile, local date, weekly totals and the latest workout. Call at the start of a conversation.",
        schema_object(),
    ),
    _spec(
        "get_workout",
        "Workout",
        "Workout with exercises and sets by id or date (YYYY-MM-DD).",
        schema_object(
            {
                "id": prop("string", ""),
                "date": prop("string", "YYYY-MM-DD"),
            }
        ),
    ),
    _spec(
        "list_workouts",
        "Workout history",
        "Workout summaries for a period. Returns exercises as ExerciseRef without duplicates.",
        schema_object(
            {
                "from": prop("string", "YYYY-MM-DD"),
                "to": prop("string", "YYYY-MM-DD"),
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            }
        ),
    ),
    _spec(
        "get_exercise_history",
        "Exercise history",
        "History of a single exercise: PR, e1RM, sessions. Use get_exercise for instructions and GIFs.",
        schema_object(
            {
                "exercise": prop("string", ""),
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            ("exercise",),
        ),
    ),
    _spec(
        "get_week_summary",
        "Week summary",
        "Volume, sets and workouts broken down by muscle group and equipment.",
        schema_object(
            {
                "from": prop("string", "YYYY-MM-DD"),
                "to": prop("string", "YYYY-MM-DD"),
            }
        ),
    ),
    _spec(
        "log_workout",
        "Log workout",
        "Create a workout with exercises and sets. request_id is required and makes retries safe.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "exercises": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "exercise": prop("string", "Exercise id or name"),
                            "sets": {
                                "type": "array",
                                "minItems": 1,
                                "items": set_input_schema(),
                            },
                        },
                        "required": ["exercise", "sets"],
                    },
                },
                "date": prop("string", "YYYY-MM-DD; defaults to today in the timezone"),
                "note": prop("string", ""),
            },
            ("request_id", "exercises"),
        ),
    ),
    _spec(
        "append_sets",
        "Append sets",
        "Append sets to an existing workout. request_id is required.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "workout_id": prop("string", ""),
                "exercise": prop("string", ""),
                "sets": {
                    "type": "array",
                    "minItems": 1,
                    "items": set_input_schema(),
                },
            },
            ("request_id", "workout_id", "exercise", "sets"),
        ),
    ),
    _spec(
        "update_set",
        "Update set",
        "Update a set's weight and/or reps. request_id is required.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "set_id": prop("string", ""),
                "weight": {"type": "number", "minimum": 0, "maximum": 500},
                "reps": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            ("request_id", "set_id"),
        ),
    ),
    _spec(
        "delete_set",
        "Delete set",
        "Soft-delete a set. request_id is required.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "set_id": prop("string", ""),
            },
            ("request_id", "set_id"),
        ),
    ),
    _spec(
        "delete_workout",
        "Delete workout",
        "Two-step deletion: without confirm_token returns a preview and a one-time token valid for 5 minutes; with the token it deletes.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "workout_id": prop("string", ""),
                "confirm_token": prop("string", ""),
            },
            ("request_id", "workout_id"),
        ),
    ),
    _spec(
        "create_custom_exercise",
        "Create custom exercise",
        "Create a personal exercise. muscle_group, equipment, category and target accept an id or a Russian label.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "name": prop("string", ""),
                "muscle_group": prop("string", ""),
                "equipment": prop("string", ""),
                "name_ru": prop("string", ""),
                "category": prop("string", ""),
                "target": prop("string", ""),
                "instructions": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            ("request_id", "name", "muscle_group", "equipment"),
        ),
    ),
    _spec(
        "set_profile",
        "Profile settings",
        "Update experience, mode, workout count, focus groups or timezone.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "experience": {
                    "type": "string",
                    "enum": ["beginner", "intermediate", "advanced"],
                },
                "mode": {"type": "string", "enum": ["growth", "maintain"]},
                "days_per_week": {"type": "integer", "minimum": 2, "maximum": 6},
                "focus_groups": {
                    "type": "array",
                    "maxItems": 3,
                    "items": {"type": "string"},
                },
                "timezone": prop("string", ""),
            },
            ("request_id",),
        ),
    ),
    _spec(
        "undo_last_change",
        "Undo last change",
        "Roll back the last write made through MCP. request_id is required.",
        schema_object({"request_id": prop("string", "")}, ("request_id",)),
    ),
]


NUTRITION_TOOL_SPECS = [
    _spec(
        "search_food_items",
        "Search food catalog",
        "Search the user's personal food catalog by name. Includes calories and macros (protein, fat, carbs) per 100 g/ml or per piece. Use it before log_meal when you do not know an id or exact name.",
        schema_object(
            {
                "query": prop("string", "Name fragment; empty lists the catalog"),
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            }
        ),
    ),
    _spec(
        "list_meals",
        "Meal history",
        "List meals for a date range with item counts, compact item previews, calories, macros (protein, fat, carbs) and their _complete flags.",
        schema_object(
            {
                "from": prop("string", "YYYY-MM-DD"),
                "to": prop("string", "YYYY-MM-DD"),
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            }
        ),
    ),
    _spec(
        "get_meal",
        "Meal",
        "Get a meal with its items, amounts, units, food catalog references, computed item calories and macros, and meal totals.",
        schema_object({"meal_id": prop("string", "")}, ("meal_id",)),
    ),
    _spec(
        "create_food_item",
        "Create food item",
        "Create a personal food catalog item. default_unit is g, ml or pcs (default g). calories (kcal) and macros protein, fat, carbs (g) are optional, per 100 g/ml for g/ml or per piece for pcs. request_id is required.",
        schema_object(
            with_nutrition_schemas(
                {
                    "request_id": prop("string", ""),
                    "name": prop("string", ""),
                    "default_unit": {
                        "type": "string",
                        "enum": ["g", "ml", "pcs"],
                    },
                }
            ),
            ("request_id", "name"),
        ),
    ),
    _spec(
        "update_food_item",
        "Update food item",
        "Rename a food item, change its default unit, or set/clear calories and macros (protein, fat, carbs). request_id is required.",
        schema_object(
            with_nutrition_schemas(
                {
                    "request_id": prop("string", ""),
                    "food_item_id": prop("string", ""),
                    "name": prop("string", ""),
                    "default_unit": {
                        "type": "string",
                        "enum": ["g", "ml", "pcs"],
                    },
                }
            ),
            ("request_id", "food_item_id"),
        ),
    ),
    _spec(
        "delete_food_item",
        "Delete food item",
        "Delete a food item from the catalog. Without confirm_token returns a preview and one-time token valid for 5 minutes; with it deletes the item from the catalog and picker. Past meals keep its name.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "food_item_id": prop("string", ""),
                "confirm_token": prop("string", ""),
            },
            ("request_id", "food_item_id"),
        ),
    ),
    _spec(
        "log_meal",
        "Log meal",
        "Create a meal with one or more food items. food_item accepts an id or exact name; unit defaults to the catalog default. request_id is required.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "date": prop(
                    "string", "YYYY-MM-DD; defaults to today in the profile timezone"
                ),
                "time": prop("string", "HH:mm"),
                "meal_type": {
                    "type": "string",
                    "enum": ["breakfast", "lunch", "dinner", "snack"],
                },
                "note": prop("string", ""),
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 100,
                    "items": nutrition_item_schema(),
                },
            },
            ("request_id", "meal_type", "items"),
        ),
    ),
    _spec(
        "update_meal",
        "Update meal",
        "Update meal fields and/or replace its items. When items is passed it is the complete desired list; omitted existing items are deleted. request_id is required.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "meal_id": prop("string", ""),
                "date": prop("string", "YYYY-MM-DD"),
                "time": prop("string", "HH:mm, empty string clears"),
                "meal_type": {
                    "type": "string",
                    "enum": ["breakfast", "lunch", "dinner", "snack"],
                },
                "note": prop("string", "Empty string clears"),
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 100,
                    "items": nutrition_item_schema(),
                },
            },
            ("request_id", "meal_id"),
        ),
    ),
    _spec(
        "delete_meal",
        "Delete meal",
        "Two-step meal deletion: without confirm_token returns a preview and one-time token valid for 5 minutes; with the token soft-deletes the meal.",
        schema_object(
            {
                "request_id": prop("string", ""),
                "meal_id": prop("string", ""),
                "confirm_token": prop("string", ""),
            },
            ("request_id", "meal_id"),
        ),
    ),
]

TOOL_SPECS = CORE_TOOL_SPECS + NUTRITION_TOOL_SPECS
ToolSpecs = TOOL_SPECS


# ---------------------------------------------------------------------------
# Result and argument helpers


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def make_result(payload: dict, is_error: bool = False) -> dict:
    return {
        "content": [{"type": "text", "text": json_text(payload)}],
        "structuredContent": payload,
        "isError": bool(is_error),
    }


Result = make_result


def _str_arg(args: dict, key: str) -> str:
    value = args.get(key)
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isfinite(value) and value == int(value):
            return str(int(value))
        return str(value)
    return ""


def _bool_arg(args: dict, key: str) -> bool:
    value = args.get(key)
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value == "true" or value == "1"
    return False


def _as_int_strict(value: Any) -> tuple[int, bool]:
    """Mirror jsonutil.AsInt: JSON numbers only (not bool/string)."""
    if isinstance(value, bool) or value is None:
        return 0, False
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return 0, False
        return int(value), True
    return 0, False


def _has_scope(identity: Any, scope: str) -> bool:
    return scope in (identity.scopes or [])


def _ensure_scope(identity: Any, scope: str) -> None:
    if not _has_scope(identity, scope):
        raise ToolError("FORBIDDEN", "Missing required scope " + scope)


def _mcp_write(identity: Any, tool: str, request_id_value: Any, fn) -> dict:
    request_id = mcp_services.require_request_id(request_id_value)
    _ensure_scope(identity, ScopeWrite)
    return mcp_services.with_idempotency(identity.user_id, request_id, tool, fn)


def _audit(
    identity: Any,
    tool: str,
    args: dict,
    summary: str,
    before=None,
    after=None,
) -> None:
    mcp_services.record_mcp_audit(
        identity.user_id,
        identity.client_id,
        tool,
        args,
        summary,
        before,
        after,
    )


# ---------------------------------------------------------------------------
# Dispatch


def dispatch_tool(identity: Any, name: str, args: dict | None) -> dict:
    user_id = identity.user_id
    if not isinstance(args, dict):
        args = {}
    handled, payload = _dispatch_nutrition(identity, name, args)
    if handled:
        return payload

    if name == "get_exercise_facets":
        _ensure_scope(identity, ScopeRead)
        facets = training_services.get_exercise_facets(user_id)
        out = {"ok": True}
        out.update(facets)
        return out

    if name == "list_muscle_groups":
        _ensure_scope(identity, ScopeRead)
        items = training_services.list_muscle_groups(
            user_id, _bool_arg(args, "include_counts")
        )
        return {"ok": True, "items": items}

    if name == "list_equipment":
        _ensure_scope(identity, ScopeRead)
        kind = _str_arg(args, "kind")
        if kind != "":
            allowed = {"free_weight", "machine", "bodyweight", "cardio", "other"}
            if kind not in allowed:
                raise ToolError(
                    "INVALID_INPUT",
                    "kind: free_weight | machine | bodyweight | cardio | other",
                )
        items = training_services.list_equipment_values(kind)
        return {"ok": True, "items": items}

    if name == "list_exercise_categories":
        _ensure_scope(identity, ScopeRead)
        items = training_services.list_exercise_categories()
        return {"ok": True, "items": items}

    if name == "search_exercises":
        _ensure_scope(identity, ScopeRead)
        return training_services.search_exercises(
            user_id,
            {
                "query": args.get("query"),
                "muscle_group": args.get("muscle_group"),
                "equipment": args.get("equipment"),
                "category": args.get("category"),
                "target": args.get("target"),
                "include_secondary": args.get("include_secondary"),
                "limit": args.get("limit"),
            },
        )

    if name == "get_exercise":
        _ensure_scope(identity, ScopeRead)
        value = _str_arg(args, "exercise_id")
        if value == "":
            value = _str_arg(args, "name")
        if value == "":
            raise ToolError("INVALID_INPUT", "Provide exercise_id or name.")
        card = training_services.get_exercise_card(user_id, value)
        return {"ok": True, "exercise": card}

    if name == "get_context":
        _ensure_scope(identity, ScopeRead)
        return training_services.get_context(user_id)

    if name == "get_workout":
        _ensure_scope(identity, ScopeRead)
        workout_id = _str_arg(args, "id")
        date = _str_arg(args, "date")
        if workout_id == "" and date == "":
            raise ToolError("INVALID_INPUT", "Provide id or date.")
        workout = training_services.get_workout(
            user_id, {"id": workout_id, "date": date}
        )
        return {"ok": True, "workout": workout}

    if name == "list_workouts":
        _ensure_scope(identity, ScopeRead)
        from_val = _str_arg(args, "from")
        if from_val == "":
            from_val = _str_arg(args, "from_date")
        return training_services.list_workouts(
            user_id,
            {
                "from": from_val,
                "to": _str_arg(args, "to"),
                "limit": args.get("limit"),
            },
        )

    if name == "get_exercise_history":
        _ensure_scope(identity, ScopeRead)
        limit = 10
        value, ok = _as_int_strict(args.get("limit"))
        if ok and value > 0:
            limit = value
        return training_services.get_exercise_history(
            user_id, _str_arg(args, "exercise"), limit
        )

    if name == "get_week_summary":
        _ensure_scope(identity, ScopeRead)
        from_val = _str_arg(args, "from")
        if from_val == "":
            from_val = _str_arg(args, "from_date")
        to_val = _str_arg(args, "to")
        if to_val == "":
            to_val = _str_arg(args, "to_date")
        return training_services.get_week_summary(
            user_id, {"from": from_val, "to": to_val}
        )

    if name == "log_workout":
        _ensure_scope(identity, ScopeWrite)
        raw_exercises = args.get("exercises")
        if not isinstance(raw_exercises, list) or len(raw_exercises) == 0:
            raise ToolError("INVALID_INPUT", "Add at least one exercise.")
        exercises_out = []
        for raw in raw_exercises:
            if not isinstance(raw, dict):
                raise ToolError("INVALID_INPUT", "Invalid exercise input.")
            raw_sets = raw.get("sets")
            if not isinstance(raw_sets, list) or len(raw_sets) == 0:
                raise ToolError(
                    "INVALID_INPUT", "Each exercise needs at least one set."
                )
            exercises_out.append(raw)
        date = args.get("date")
        note = args.get("note")

        def run_log():
            response = training_services.log_workout(
                user_id,
                {"date": date, "note": note, "exercises": exercises_out},
            )
            wid = _str_arg(
                ((response.get("workout") or {}).get("workout") or {}), "id"
            )
            _audit(
                identity,
                "log_workout",
                {
                    "request_id": args.get("request_id"),
                    "date": date,
                    "note": note,
                    "exercises": exercises_out,
                },
                "workout " + wid,
                None,
                {"kind": "workout", "workout": response.get("workout")},
            )
            return response

        return _mcp_write(identity, "log_workout", args.get("request_id"), run_log)

    if name == "append_sets":
        _ensure_scope(identity, ScopeWrite)
        workout_id = _str_arg(args, "workout_id")
        exercise = _str_arg(args, "exercise")
        raw_sets = args.get("sets")
        if not isinstance(raw_sets, list) or len(raw_sets) == 0:
            raise ToolError("INVALID_INPUT", "At least one set is required.")

        def run_append():
            before = training_services.workout_snapshot(user_id, workout_id)
            response = training_services.append_sets(
                user_id,
                {
                    "workout_id": workout_id,
                    "exercise": exercise,
                    "sets": raw_sets,
                },
            )
            before_snap = (
                {"kind": "workout", "workout": before} if before is not None else None
            )
            _audit(
                identity,
                "append_sets",
                {
                    "request_id": args.get("request_id"),
                    "workout_id": workout_id,
                    "exercise": exercise,
                    "sets": raw_sets,
                },
                "workout " + workout_id,
                before_snap,
                {"kind": "workout", "workout": response.get("workout")},
            )
            return response

        return _mcp_write(identity, "append_sets", args.get("request_id"), run_append)

    if name == "update_set":
        _ensure_scope(identity, ScopeWrite)
        set_id = _str_arg(args, "set_id")
        weight = args.get("weight")
        reps = args.get("reps")

        def run_update_set():
            before = training_services.set_snapshot(user_id, set_id)
            patch: dict[str, Any] = {"set_id": set_id}
            if "weight" in args:
                patch["weight"] = args["weight"]
            if "reps" in args:
                patch["reps"] = args["reps"]
            response = training_services.update_set(user_id, patch)
            after = training_services.set_snapshot(user_id, set_id)
            _audit(
                identity,
                "update_set",
                {
                    "request_id": args.get("request_id"),
                    "set_id": set_id,
                    "weight": weight,
                    "reps": reps,
                },
                "set " + set_id,
                before,
                after,
            )
            return response

        return _mcp_write(identity, "update_set", args.get("request_id"), run_update_set)

    if name == "delete_set":
        _ensure_scope(identity, ScopeWrite)
        set_id = _str_arg(args, "set_id")

        def run_delete_set():
            before = training_services.set_snapshot(user_id, set_id)
            response = training_services.delete_set(user_id, set_id)
            after = training_services.set_snapshot(user_id, set_id)
            _audit(
                identity,
                "delete_set",
                {
                    "request_id": args.get("request_id"),
                    "set_id": set_id,
                },
                "set " + set_id,
                before,
                after,
            )
            return response

        return _mcp_write(identity, "delete_set", args.get("request_id"), run_delete_set)

    if name == "delete_workout":
        _ensure_scope(identity, ScopeWrite)
        workout_id = _str_arg(args, "workout_id")
        confirm_token = _str_arg(args, "confirm_token")

        def run_delete_workout():
            if confirm_token == "":
                preview = training_services.workout_snapshot(user_id, workout_id)
                if preview is None:
                    raise ToolError("WORKOUT_NOT_FOUND", "Workout not found.")
                confirm = mcp_services.create_delete_workout_confirm(
                    user_id, workout_id
                )
                return {
                    "ok": True,
                    "requires_confirmation": True,
                    "preview": preview,
                    "confirm_token": confirm["token"],
                    "expires_at": confirm["expiresAt"],
                    "hint": "Show the preview to the user. To proceed, call delete_workout with confirm_token.",
                }
            action_payload = mcp_services.consume_confirm_token(
                user_id, confirm_token, "delete_workout"
            )
            if _str_arg(action_payload, "workoutId") != workout_id:
                raise ToolError(
                    "CONFIRM_INVALID",
                    "The token was issued for a different workout.",
                )
            before = training_services.workout_snapshot(user_id, workout_id)
            response = training_services.soft_delete_workout(user_id, workout_id)
            after = training_services.workout_snapshot(user_id, workout_id)
            before_snap = (
                {"kind": "workout", "workout": before} if before is not None else None
            )
            after_snap = (
                {"kind": "workout", "workout": after} if after is not None else None
            )
            _audit(
                identity,
                "delete_workout",
                {
                    "request_id": args.get("request_id"),
                    "workout_id": workout_id,
                    "confirm_token": confirm_token,
                },
                "workout " + workout_id,
                before_snap,
                after_snap,
            )
            deleted_id = _str_arg(
                ((response.get("workout") or {}).get("workout") or {}), "id"
            )
            return {
                "ok": True,
                "requires_confirmation": False,
                "deleted_workout_id": deleted_id,
                "deleted_at": response.get("deleted_at"),
                "workout": response.get("workout"),
            }

        return _mcp_write(
            identity, "delete_workout", args.get("request_id"), run_delete_workout
        )

    if name == "create_custom_exercise":
        _ensure_scope(identity, ScopeWrite)
        name_arg = _str_arg(args, "name")
        muscle_group = _str_arg(args, "muscle_group")
        equipment = _str_arg(args, "equipment")
        name_ru = _str_arg(args, "name_ru")
        category = _str_arg(args, "category")
        target = _str_arg(args, "target")
        instructions = args.get("instructions")

        def run_custom():
            created = training_services.create_custom_exercise(
                user_id,
                {
                    "name": name_arg,
                    "nameRu": name_ru,
                    "muscleGroup": muscle_group,
                    "equipment": equipment,
                    "category": category,
                    "target": target,
                    "instructions": instructions,
                },
            )
            created_id = _str_arg(created, "id")
            _audit(
                identity,
                "create_custom_exercise",
                {
                    "request_id": args.get("request_id"),
                    "name": name_arg,
                    "name_ru": name_ru,
                    "muscle_group": muscle_group,
                    "equipment": equipment,
                    "category": category,
                    "target": target,
                    "instructions": instructions,
                },
                "exercise " + created_id,
                None,
                {"kind": "exercise", "exerciseId": created_id},
            )
            return {"ok": True, "exercise": created.get("ref")}

        return _mcp_write(
            identity, "create_custom_exercise", args.get("request_id"), run_custom
        )

    if name == "set_profile":
        _ensure_scope(identity, ScopeWrite)
        experience = args.get("experience")
        mode = args.get("mode")
        days = args.get("days_per_week")
        focus = args.get("focus_groups")
        timezone = args.get("timezone")

        def run_profile():
            before = training_services.profile_snapshot(user_id)
            if before is None:
                training_services.get_or_create_profile(user_id)
                before = training_services.profile_snapshot(user_id)
            profile = training_services.update_profile(
                user_id,
                {
                    "experience": experience,
                    "mode": mode,
                    "days_per_week": days,
                    "focus_groups": focus,
                    "timezone": timezone,
                },
            )
            _audit(
                identity,
                "set_profile",
                {
                    "request_id": args.get("request_id"),
                    "experience": experience,
                    "mode": mode,
                    "days_per_week": days,
                    "focus_groups": focus,
                    "timezone": timezone,
                },
                "profile",
                before,
                {"kind": "profile", "profile": profile},
            )
            return {"ok": True, "profile": profile}

        return _mcp_write(identity, "set_profile", args.get("request_id"), run_profile)

    if name == "undo_last_change":
        _ensure_scope(identity, ScopeWrite)

        def run_undo():
            result = mcp_services.undo_last_change(user_id)
            mcp_services.record_mcp_audit(
                user_id,
                identity.client_id,
                "undo_last_change",
                args,
                "undone",
                None,
                None,
            )
            return result

        return _mcp_write(
            identity, "undo_last_change", args.get("request_id"), run_undo
        )

    raise ToolError("INVALID_INPUT", "Unknown tool: " + name)


def _dispatch_nutrition(identity: Any, name: str, args: dict) -> tuple[bool, dict]:
    user_id = identity.user_id

    if name == "search_food_items":
        _ensure_scope(identity, ScopeRead)
        limit = 20
        value, ok = _as_int_strict(args.get("limit"))
        if ok and value > 0:
            limit = value
        items = nutrition_services.search_food_items(
            user_id, _str_arg(args, "query"), limit
        )
        return True, {"ok": True, "items": items}

    if name == "list_meals":
        _ensure_scope(identity, ScopeRead)
        return True, nutrition_services.list_meals(user_id, args)

    if name == "get_meal":
        _ensure_scope(identity, ScopeRead)
        meal_id = _str_arg(args, "meal_id")
        if meal_id == "":
            raise ToolError("INVALID_INPUT", "meal_id is required.")
        meal = nutrition_services.get_meal(user_id, meal_id)
        return True, {"ok": True, "meal": meal}

    if name == "create_food_item":
        _ensure_scope(identity, ScopeWrite)
        name_arg = _str_arg(args, "name")
        unit_arg = _str_arg(args, "default_unit")

        def run_create_food():
            created = nutrition_services.create_food_item(
                user_id, name_arg, unit_arg, args
            )
            item_id = _str_arg(created, "id")
            after = nutrition_services.food_item_snapshot(user_id, item_id)
            _audit(
                identity,
                "create_food_item",
                {
                    "request_id": args.get("request_id"),
                    "name": name_arg,
                    "default_unit": unit_arg,
                    "calories": args.get("calories"),
                    "protein": args.get("protein"),
                    "fat": args.get("fat"),
                    "carbs": args.get("carbs"),
                },
                "food_item " + item_id,
                None,
                after,
            )
            return {"ok": True, "food_item": created}

        return True, _mcp_write(
            identity, "create_food_item", args.get("request_id"), run_create_food
        )

    if name == "update_food_item":
        _ensure_scope(identity, ScopeWrite)
        item_id = _str_arg(args, "food_item_id")

        def run_update_food():
            before = nutrition_services.food_item_snapshot(user_id, item_id)
            if before is None:
                raise ToolError("FOOD_ITEM_NOT_FOUND", "Food item not found.")
            patch: dict[str, Any] = {}
            for key in (
                "name",
                "default_unit",
                "calories",
                "protein",
                "fat",
                "carbs",
            ):
                if key in args:
                    patch[key] = args[key]
            updated = nutrition_services.update_food_item(user_id, item_id, patch)
            after = nutrition_services.food_item_snapshot(user_id, item_id)
            _audit(
                identity,
                "update_food_item",
                {
                    "request_id": args.get("request_id"),
                    "food_item_id": item_id,
                    "name": args.get("name"),
                    "default_unit": args.get("default_unit"),
                    "calories": args.get("calories"),
                    "protein": args.get("protein"),
                    "fat": args.get("fat"),
                    "carbs": args.get("carbs"),
                },
                "food_item " + item_id,
                before,
                after,
            )
            return {"ok": True, "food_item": updated}

        return True, _mcp_write(
            identity, "update_food_item", args.get("request_id"), run_update_food
        )

    if name == "delete_food_item":
        _ensure_scope(identity, ScopeWrite)
        item_id = _str_arg(args, "food_item_id")
        confirm_token = _str_arg(args, "confirm_token")

        def run_delete_food():
            before = nutrition_services.food_item_snapshot(user_id, item_id)
            if before is None:
                raise ToolError("FOOD_ITEM_NOT_FOUND", "Food item not found.")
            before_item = before.get("foodItem")
            if isinstance(before_item, dict) and before_item.get("isActive") is False:
                raise ToolError("FOOD_ITEM_NOT_FOUND", "Food item not found.")
            if confirm_token == "":
                uses = nutrition_services.food_item_uses(user_id, item_id)
                confirm = mcp_services.create_confirm(
                    user_id, "delete_food_item", {"foodItemId": item_id}
                )
                return {
                    "ok": True,
                    "requires_confirmation": True,
                    "preview": before,
                    "usage_count": uses,
                    "confirm_token": confirm["token"],
                    "expires_at": confirm["expiresAt"],
                    "hint": "Show the preview to the user. To proceed, call delete_food_item with confirm_token.",
                }
            action_payload = mcp_services.consume_confirm_token(
                user_id, confirm_token, "delete_food_item"
            )
            if _str_arg(action_payload, "foodItemId") != item_id:
                raise ToolError(
                    "CONFIRM_INVALID",
                    "The token was issued for a different food item.",
                )
            deleted = nutrition_services.delete_food_item(user_id, item_id)
            after = nutrition_services.food_item_snapshot(user_id, item_id)
            _audit(
                identity,
                "delete_food_item",
                {
                    "request_id": args.get("request_id"),
                    "food_item_id": item_id,
                    "confirm_token": confirm_token,
                },
                "food_item " + item_id,
                before,
                after,
            )
            return {
                "ok": True,
                "requires_confirmation": False,
                "deleted": True,
                "food_item": deleted,
            }

        return True, _mcp_write(
            identity, "delete_food_item", args.get("request_id"), run_delete_food
        )

    if name == "log_meal":
        _ensure_scope(identity, ScopeWrite)

        def run_log_meal():
            created = nutrition_services.log_meal(user_id, args)
            meal_map = created.get("meal") if isinstance(created, dict) else {}
            meal_id = _str_arg(meal_map if isinstance(meal_map, dict) else {}, "id")
            after = nutrition_services.meal_snapshot(user_id, meal_id)
            _audit(
                identity,
                "log_meal",
                args,
                "meal " + meal_id,
                None,
                after,
            )
            return {"ok": True, "meal": created}

        return True, _mcp_write(
            identity, "log_meal", args.get("request_id"), run_log_meal
        )

    if name == "update_meal":
        _ensure_scope(identity, ScopeWrite)
        meal_id = _str_arg(args, "meal_id")

        def run_update_meal():
            before = nutrition_services.meal_snapshot(user_id, meal_id)
            if before is None:
                raise ToolError("MEAL_NOT_FOUND", "Meal not found.")
            before_meal = before.get("meal") if isinstance(before, dict) else None
            if isinstance(before_meal, dict) and before_meal.get("deletedAt") is not None:
                raise ToolError("MEAL_NOT_FOUND", "Meal not found.")
            patch: dict[str, Any] = {"meal_id": meal_id}
            for key in ("date", "time", "meal_type", "note", "items"):
                if key in args:
                    patch[key] = args[key]
            updated = nutrition_services.update_meal(user_id, meal_id, patch)
            after = nutrition_services.meal_snapshot(user_id, meal_id)
            _audit(
                identity,
                "update_meal",
                args,
                "meal " + meal_id,
                before,
                after,
            )
            return {"ok": True, "meal": updated}

        return True, _mcp_write(
            identity, "update_meal", args.get("request_id"), run_update_meal
        )

    if name == "delete_meal":
        _ensure_scope(identity, ScopeWrite)
        meal_id = _str_arg(args, "meal_id")
        confirm_token = _str_arg(args, "confirm_token")

        def run_delete_meal():
            before = nutrition_services.meal_snapshot(user_id, meal_id)
            if before is None:
                raise ToolError("MEAL_NOT_FOUND", "Meal not found.")
            before_meal = before.get("meal") if isinstance(before, dict) else None
            if isinstance(before_meal, dict) and before_meal.get("deletedAt") is not None:
                raise ToolError("MEAL_NOT_FOUND", "Meal not found.")
            if confirm_token == "":
                confirm = mcp_services.create_confirm(
                    user_id, "delete_meal", {"mealId": meal_id}
                )
                return {
                    "ok": True,
                    "requires_confirmation": True,
                    "preview": before,
                    "confirm_token": confirm["token"],
                    "expires_at": confirm["expiresAt"],
                    "hint": "Show the preview to the user. To proceed, call delete_meal with confirm_token.",
                }
            action_payload = mcp_services.consume_confirm_token(
                user_id, confirm_token, "delete_meal"
            )
            if _str_arg(action_payload, "mealId") != meal_id:
                raise ToolError(
                    "CONFIRM_INVALID",
                    "The token was issued for a different meal.",
                )
            deleted = nutrition_services.soft_delete_meal(user_id, meal_id)
            after = nutrition_services.meal_snapshot(user_id, meal_id)
            _audit(
                identity,
                "delete_meal",
                {
                    "request_id": args.get("request_id"),
                    "meal_id": meal_id,
                    "confirm_token": confirm_token,
                },
                "meal " + meal_id,
                before,
                after,
            )
            return {
                "ok": True,
                "requires_confirmation": False,
                "deleted_meal_id": meal_id,
                "deleted_at": deleted.get("deleted_at"),
                "meal": deleted.get("meal"),
            }

        return True, _mcp_write(
            identity, "delete_meal", args.get("request_id"), run_delete_meal
        )

    return False, {}


__all__ = [
    "CORE_TOOL_SPECS",
    "NUTRITION_TOOL_SPECS",
    "TOOL_SPECS",
    "ToolSpecs",
    "dispatch_tool",
    "json_text",
    "make_result",
    "Result",
]
