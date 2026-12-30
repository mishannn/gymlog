"""Validation and row-level transformation of legacy tables to target shapes."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Callable

from apps.accounts.hashers import wrap_imported_hash

from .normalize import (
    ValidationProblem,
    optional_bool,
    optional_datetime,
    optional_float,
    optional_int,
    optional_text,
    parse_json_value,
    require_bool,
    require_datetime,
    require_float,
    require_int,
    require_text,
)


REQUIRED_SOURCE_COLUMNS: dict[str, tuple[str, ...]] = {
    "user": (
        "id", "name", "email", "emailVerified", "image", "createdAt",
        "updatedAt", "role", "banned", "banReason", "banExpires",
    ),
    "account": (
        "id", "accountId", "providerId", "userId", "accessToken",
        "refreshToken", "idToken", "accessTokenExpiresAt",
        "refreshTokenExpiresAt", "scope", "password", "createdAt", "updatedAt",
    ),
    "user_approval": (
        "user_id", "status", "requested_at", "reviewed_at", "reviewed_by", "note",
    ),
    "muscle_groups": (
        "id", "label_ru", "label_en", "hint_ru", "sort_order", "growth_base", "size_weight",
    ),
    "equipment": ("id", "label_ru", "label_en", "kind", "sort_order"),
    "exercise_categories": ("id", "label_ru", "label_en", "sort_order"),
    "exercise_targets": ("id", "label_ru", "label_en"),
    "exercises": (
        "id", "dataset_id", "owner_id", "name_en", "name_ru", "search_text",
        "primary_muscle_group_id", "equipment_id", "category_id", "target_id",
        "instructions_ru", "media_url", "attribution", "is_custom", "is_active",
        "created_at", "updated_at",
    ),
    "exercise_aliases": (
        "id", "exercise_id", "alias", "normalized_alias", "locale", "user_id", "source",
    ),
    "exercise_secondary_muscle_groups": ("exercise_id", "muscle_group_id", "position"),
    "workouts": (
        "id", "user_id", "date", "start_time", "end_time", "note", "created_at",
        "updated_at", "deleted_at", "source",
    ),
    "workout_exercises": (
        "id", "workout_id", "exercise_id", "position", "created_at", "updated_at",
    ),
    "sets": (
        "id", "workout_id", "exercise_id", "position", "weight_kg", "reps",
        "created_at", "updated_at", "deleted_at",
    ),
    "user_profiles": (
        "user_id", "timezone", "units", "experience", "mode", "days_per_week",
        "focus_groups", "created_at", "updated_at",
    ),
    "food_items": (
        "id", "owner_id", "name", "normalized_name", "default_unit", "is_active",
        "created_at", "updated_at", "calories", "protein", "fat", "carbs",
    ),
    "meals": (
        "id", "user_id", "date", "time", "meal_type", "note", "created_at",
        "updated_at", "deleted_at", "source",
    ),
    "meal_items": (
        "id", "meal_id", "food_item_id", "position", "amount", "unit",
        "created_at", "updated_at", "deleted_at",
    ),
    "oauthClient": (
        "id", "clientId", "clientSecret", "clientDiscoveryId", "disabled",
        "skipConsent", "enableEndSession", "subjectType", "scopes",
        "clientCredentialsScopes", "userId", "createdAt", "updatedAt", "name",
        "uri", "icon", "contacts", "tos", "policy", "softwareId",
        "softwareVersion", "softwareStatement", "redirectUris",
        "postLogoutRedirectUris", "backchannelLogoutUri",
        "backchannelLogoutSessionRequired", "tokenEndpointAuthMethod",
        "applicationType", "jwks", "jwksUri", "grantTypes", "responseTypes",
        "requirePKCE", "dpopBoundAccessTokens", "referenceId", "metadata",
    ),
    "oauthResource": (
        "id", "identifier", "name", "accessTokenTtl", "refreshTokenTtl",
        "signingAlgorithm", "signingKeyId", "allowedScopes", "customClaims",
        "dpopBoundAccessTokensRequired", "disabled", "createdAt", "updatedAt",
        "policyVersion", "metadata",
    ),
    "oauthClientResource": (
        "id", "clientId", "resourceId", "metadata", "createdAt",
    ),
    "oauthConsent": (
        "id", "clientId", "userId", "referenceId", "resources",
        "requestedUserInfoClaims", "scopes", "createdAt", "updatedAt",
    ),
    "admin_audit": (
        "id", "actor_user_id", "action", "target_type", "target_id",
        "detail_json", "ip_address", "created_at",
    ),
    "idempotency_keys": (
        "user_id", "request_id", "tool", "response_json", "created_at",
    ),
    "pending_actions": (
        "id", "user_id", "action", "payload_json", "expires_at", "consumed_at",
    ),
    "mcp_audit": (
        "id", "user_id", "client_id", "tool", "args_json", "result_summary",
        "before_json", "after_json", "created_at",
    ),
    "rate_limits": (
        "key", "attempts15", "window15_start", "attempts60", "window60_start",
        "attempts1440", "window1440_start", "blocked_until", "updated_at",
    ),
}

# Source tables intentionally not migrated because the new deployment issues
# fresh sessions, OAuth tokens/codes and its own signing key.
SKIPPED_SOURCE_TABLES = (
    "session",
    "verification",
    "jwks",
    "oauthRefreshToken",
    "oauthAccessToken",
    "oauthClientAssertion",
    "oauth_authorization_codes",
)

MEAL_TYPES = {"breakfast", "lunch", "dinner", "snack"}
FOOD_UNITS = {"g", "ml", "pcs"}
APPROVAL_STATUSES = {"pending", "approved", "rejected"}


def _validated_json_text(
    value: Any,
    field: str,
    *,
    required: bool,
    allow_pending_sentinel: bool = False,
) -> str | None:
    if value is None:
        if required:
            raise ValidationProblem("missing_required", f"{field} is required")
        return None
    text = require_text(
        value, field, non_empty=required
    )
    if allow_pending_sentinel and text == "__pending__":
        return text
    if text == "":
        return text
    try:
        json.loads(text)
    except (ValueError, TypeError, RecursionError):
        raise ValidationProblem("invalid_json", f"{field} is not valid JSON") from None
    return text


class TransformContext:
    def __init__(self) -> None:
        self.issues: list[dict[str, str]] = []
        self.warnings: list[dict[str, str]] = []

    def issue(self, table: str, code: str, message: str) -> None:
        self.issues.append({"table": table, "code": code, "message": message})

    def warn(self, table: str, code: str, message: str) -> None:
        self.warnings.append({"table": table, "code": code, "message": message})


def _row_issue(
    ctx: TransformContext,
    source_table: str,
    index: int,
    exc: ValidationProblem,
) -> None:
    ctx.issue(source_table, exc.code, f"row {index + 1}: {exc.message}")


def _convert_rows(
    rows: list[dict[str, Any]],
    source_table: str,
    ctx: TransformContext,
    fn: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        try:
            record = fn(row)
        except ValidationProblem as exc:
            _row_issue(ctx, source_table, index, exc)
            continue
        except Exception:
            ctx.issue(
                source_table,
                "invalid_row",
                f"row {index + 1}: could not be parsed",
            )
            continue
        if record is not None:
            result.append(record)
    return result


def _parse_credential_accounts(
    account_rows: list[dict[str, Any]], ctx: TransformContext
) -> tuple[dict[str, str], list[tuple[int, str]]]:
    credentials: dict[str, str] = {}
    account_user_refs: list[tuple[int, str]] = []
    seen_credential: set[str] = set()
    for index, row in enumerate(account_rows):
        try:
            account_user_refs.append(
                (
                    index,
                    require_text(row.get("userId"), "userId", non_empty=True),
                )
            )
            provider = require_text(
                row.get("providerId"), "providerId", non_empty=True
            )
            if provider != "credential":
                continue
            user_id = require_text(row.get("userId"), "userId", non_empty=True)
            if user_id in seen_credential:
                raise ValidationProblem(
                    "duplicate_credential_account",
                    "multiple credential accounts for one user",
                )
            seen_credential.add(user_id)
            raw_password = row.get("password")
            if raw_password is None or raw_password == "":
                credentials[user_id] = ""
                continue
            if not isinstance(raw_password, str):
                raise ValidationProblem(
                    "invalid_password_hash", "password must be text"
                )
            if not (
                raw_password.startswith("$argon2")
                or raw_password.startswith("argon2id_go$")
                or raw_password.startswith("scrypt_legacy$")
                or ":" in raw_password
            ):
                raise ValidationProblem(
                    "invalid_password_hash", "unsupported password hash format"
                )
            wrapped = wrap_imported_hash(raw_password)
            credentials[user_id] = wrapped
            if len(wrapped) > 128:
                ctx.warn(
                    "account",
                    "password_exceeds_target_max_length",
                    "wrapped legacy scrypt hash exceeds accounts_user.password "
                    f"max_length=128 (row {index + 1})",
                )
        except ValidationProblem as exc:
            _row_issue(ctx, "account", index, exc)
        except Exception:
            ctx.issue("account", "invalid_row", f"row {index + 1}: could not be parsed")
    return credentials, account_user_refs


def transform_users(
    rows: list[dict[str, Any]],
    credentials: dict[str, str],
    ctx: TransformContext,
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        user_id = require_text(row.get("id"), "id", max_length=64, non_empty=True)
        email = require_text(row.get("email"), "email", max_length=254, non_empty=True)
        name = require_text(row.get("name"), "name")
        image = optional_text(row.get("image"), "image", default="")
        role = optional_text(row.get("role"), "role", max_length=16, default="")
        if role in (None, ""):
            role = "user"
        role_parts = [part.strip() for part in role.split(",")]
        if not role_parts or any(part not in ("admin", "user") for part in role_parts):
            raise ValidationProblem("invalid_role", "unknown user role")
        banned = optional_bool(row.get("banned"), "banned", default=False)
        return {
            "id": user_id,
            "password": credentials.get(user_id, ""),
            "last_login": None,
            "email": email,
            "name": name,
            "email_verified": require_bool(
                row.get("emailVerified"), "emailVerified"
            ),
            "image": image or "",
            "created_at": require_datetime(row.get("createdAt"), "createdAt"),
            "updated_at": require_datetime(row.get("updatedAt"), "updatedAt"),
            "role": role,
            "banned": bool(banned),
            "ban_reason": optional_text(row.get("banReason"), "banReason", default="")
            or "",
            "ban_expires": optional_datetime(row.get("banExpires"), "banExpires"),
        }

    return _convert_rows(rows, "user", ctx, convert)


def transform_approvals(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        status = require_text(row.get("status"), "status", max_length=16, non_empty=True)
        if status not in APPROVAL_STATUSES:
            raise ValidationProblem("invalid_status", "unknown approval status")
        return {
            "user_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "status": status,
            "requested_at": require_int(row.get("requested_at"), "requested_at"),
            "reviewed_at": optional_int(row.get("reviewed_at"), "reviewed_at"),
            "reviewed_by": optional_text(
                row.get("reviewed_by"), "reviewed_by", max_length=64, default=""
            )
            or "",
            "note": optional_text(row.get("note"), "note", default="") or "",
        }

    return _convert_rows(rows, "user_approval", ctx, convert)


def transform_muscle_groups(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "label_ru": require_text(row.get("label_ru"), "label_ru", max_length=200),
            "label_en": require_text(row.get("label_en"), "label_en", max_length=200),
            "hint_ru": optional_text(row.get("hint_ru"), "hint_ru"),
            "sort_order": require_int(row.get("sort_order"), "sort_order"),
            "growth_base": optional_int(row.get("growth_base"), "growth_base"),
            "size_weight": optional_float(row.get("size_weight"), "size_weight"),
        }

    return _convert_rows(rows, "muscle_groups", ctx, convert)


def transform_equipment(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "label_ru": require_text(row.get("label_ru"), "label_ru", max_length=200),
            "label_en": require_text(row.get("label_en"), "label_en", max_length=200),
            "kind": require_text(row.get("kind"), "kind", max_length=32),
            "sort_order": require_int(row.get("sort_order"), "sort_order"),
        }

    return _convert_rows(rows, "equipment", ctx, convert)


def transform_categories(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "label_ru": require_text(row.get("label_ru"), "label_ru", max_length=200),
            "label_en": require_text(row.get("label_en"), "label_en", max_length=200),
            "sort_order": require_int(row.get("sort_order"), "sort_order"),
        }

    return _convert_rows(rows, "exercise_categories", ctx, convert)


def transform_targets(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "label_ru": require_text(row.get("label_ru"), "label_ru", max_length=200),
            "label_en": require_text(row.get("label_en"), "label_en", max_length=200),
        }

    return _convert_rows(rows, "exercise_targets", ctx, convert)


def transform_exercises(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        raw_instructions = row.get("instructions_ru")
        if raw_instructions is None or raw_instructions == "":
            instructions = []
        else:
            instructions = parse_json_value(
                raw_instructions, "instructions_ru", nullable=False, expect=list
            )
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "dataset_id": optional_text(
                row.get("dataset_id"), "dataset_id", max_length=64
            ),
            "owner_id": optional_text(
                row.get("owner_id"), "owner_id", max_length=64
            ),
            "name_en": require_text(row.get("name_en"), "name_en"),
            "name_ru": require_text(row.get("name_ru"), "name_ru"),
            "search_text": require_text(row.get("search_text"), "search_text"),
            "primary_muscle_group_id": require_text(
                row.get("primary_muscle_group_id"),
                "primary_muscle_group_id",
                max_length=64,
                non_empty=True,
            ),
            "equipment_id": require_text(
                row.get("equipment_id"), "equipment_id", max_length=64, non_empty=True
            ),
            "category_id": require_text(
                row.get("category_id"), "category_id", max_length=64, non_empty=True
            ),
            "target_id": optional_text(
                row.get("target_id"), "target_id", max_length=64
            ),
            "instructions_ru": instructions,
            "media_url": optional_text(row.get("media_url"), "media_url"),
            "attribution": optional_text(row.get("attribution"), "attribution"),
            "is_custom": require_bool(row.get("is_custom"), "is_custom"),
            "is_active": require_bool(row.get("is_active"), "is_active"),
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
        }

    return _convert_rows(rows, "exercises", ctx, convert)


def transform_aliases(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "exercise_id": require_text(
                row.get("exercise_id"), "exercise_id", max_length=64, non_empty=True
            ),
            "alias": require_text(row.get("alias"), "alias"),
            "normalized_alias": require_text(
                row.get("normalized_alias"), "normalized_alias"
            ),
            "locale": require_text(row.get("locale"), "locale", max_length=16),
            "user_id": optional_text(row.get("user_id"), "user_id", max_length=64),
            "source": require_text(row.get("source"), "source", max_length=32),
        }

    return _convert_rows(rows, "exercise_aliases", ctx, convert)


def transform_secondary_muscles(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "exercise_id": require_text(
                row.get("exercise_id"), "exercise_id", max_length=64, non_empty=True
            ),
            "muscle_group_id": require_text(
                row.get("muscle_group_id"),
                "muscle_group_id",
                max_length=64,
                non_empty=True,
            ),
            "position": require_int(row.get("position"), "position"),
        }

    return _convert_rows(
        rows, "exercise_secondary_muscle_groups", ctx, convert
    )


def transform_workouts(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "user_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "date": require_text(row.get("date"), "date", max_length=10, non_empty=True),
            "start_time": optional_text(
                row.get("start_time"), "start_time", max_length=16
            ),
            "end_time": optional_text(
                row.get("end_time"), "end_time", max_length=16
            ),
            "note": optional_text(row.get("note"), "note"),
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
            "deleted_at": optional_int(row.get("deleted_at"), "deleted_at"),
            "source": require_text(row.get("source"), "source", max_length=32),
        }

    return _convert_rows(rows, "workouts", ctx, convert)


def transform_workout_exercises(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "workout_id": require_text(
                row.get("workout_id"), "workout_id", max_length=64, non_empty=True
            ),
            "exercise_id": require_text(
                row.get("exercise_id"), "exercise_id", max_length=64, non_empty=True
            ),
            "position": require_int(row.get("position"), "position"),
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
        }

    return _convert_rows(rows, "workout_exercises", ctx, convert)


def transform_sets(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "workout_id": require_text(
                row.get("workout_id"), "workout_id", max_length=64, non_empty=True
            ),
            "exercise_id": require_text(
                row.get("exercise_id"), "exercise_id", max_length=64, non_empty=True
            ),
            "position": require_int(row.get("position"), "position"),
            "weight_kg": require_float(row.get("weight_kg"), "weight_kg"),
            "reps": require_int(row.get("reps"), "reps"),
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
            "deleted_at": optional_int(row.get("deleted_at"), "deleted_at"),
        }

    return _convert_rows(rows, "sets", ctx, convert)


def transform_profiles(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        focus = parse_json_value(
            row.get("focus_groups"), "focus_groups", nullable=False, expect=list
        )
        return {
            "user_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "timezone": require_text(
                row.get("timezone"), "timezone", max_length=64, non_empty=True
            ),
            "units": require_text(row.get("units"), "units", max_length=16),
            "experience": require_text(
                row.get("experience"), "experience", max_length=20
            ),
            "mode": require_text(row.get("mode"), "mode", max_length=20),
            "days_per_week": require_int(row.get("days_per_week"), "days_per_week"),
            "focus_groups": focus,
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
        }

    return _convert_rows(rows, "user_profiles", ctx, convert)


def transform_food_items(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        unit = require_text(row.get("default_unit"), "default_unit", max_length=8)
        if unit not in FOOD_UNITS:
            raise ValidationProblem("invalid_unit", "unknown default_unit")
        return {
            "id": require_text(row.get("id"), "id", max_length=200, non_empty=True),
            "owner_id": require_text(
                row.get("owner_id"), "owner_id", max_length=64, non_empty=True
            ),
            "name": require_text(row.get("name"), "name", max_length=120),
            "normalized_name": require_text(
                row.get("normalized_name"), "normalized_name", max_length=120
            ),
            "default_unit": unit,
            "calories": optional_float(row.get("calories"), "calories"),
            "protein": optional_float(row.get("protein"), "protein"),
            "fat": optional_float(row.get("fat"), "fat"),
            "carbs": optional_float(row.get("carbs"), "carbs"),
            "is_active": require_bool(row.get("is_active"), "is_active"),
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
        }

    return _convert_rows(rows, "food_items", ctx, convert)


def transform_meals(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        meal_type = require_text(row.get("meal_type"), "meal_type", max_length=16)
        if meal_type not in MEAL_TYPES:
            raise ValidationProblem("invalid_meal_type", "unknown meal_type")
        return {
            "id": require_text(row.get("id"), "id", max_length=200, non_empty=True),
            "owner_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "date": require_text(row.get("date"), "date", max_length=10, non_empty=True),
            "time": optional_text(row.get("time"), "time", max_length=5),
            "meal_type": meal_type,
            "note": optional_text(row.get("note"), "note"),
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
            "deleted_at": optional_int(row.get("deleted_at"), "deleted_at"),
            "source": require_text(row.get("source"), "source", max_length=16),
        }

    return _convert_rows(rows, "meals", ctx, convert)


def transform_meal_items(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        unit = require_text(row.get("unit"), "unit", max_length=8)
        if unit not in FOOD_UNITS:
            raise ValidationProblem("invalid_unit", "unknown unit")
        return {
            "id": require_text(row.get("id"), "id", max_length=200, non_empty=True),
            "meal_id": require_text(
                row.get("meal_id"), "meal_id", max_length=200, non_empty=True
            ),
            "food_id": require_text(
                row.get("food_item_id"), "food_item_id", max_length=200, non_empty=True
            ),
            "position": require_int(row.get("position"), "position"),
            "amount": require_float(row.get("amount"), "amount"),
            "unit": unit,
            "created_at": require_int(row.get("created_at"), "created_at"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
            "deleted_at": optional_int(row.get("deleted_at"), "deleted_at"),
        }

    return _convert_rows(rows, "meal_items", ctx, convert)


def transform_oauth_clients(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        scopes = parse_json_value(
            row.get("scopes"), "scopes", nullable=False, expect=list, has_default=True, default=[]
        )
        redirect_uris = parse_json_value(
            row.get("redirectUris"), "redirectUris", nullable=False, expect=list
        )
        return {
            "id": require_text(row.get("id"), "id", max_length=128, non_empty=True),
            "client_id": require_text(
                row.get("clientId"), "clientId", max_length=2048, non_empty=True
            ),
            "client_secret": optional_text(row.get("clientSecret"), "clientSecret"),
            "client_discovery_id": optional_text(
                row.get("clientDiscoveryId"), "clientDiscoveryId", max_length=2048
            ),
            "disabled": bool(
                optional_bool(row.get("disabled"), "disabled", default=False)
            ),
            "skip_consent": bool(
                optional_bool(row.get("skipConsent"), "skipConsent", default=False)
            ),
            "enable_end_session": optional_bool(
                row.get("enableEndSession"), "enableEndSession", default=None
            ),
            "subject_type": optional_text(
                row.get("subjectType"), "subjectType", max_length=64
            ),
            "scopes": scopes,
            "client_credentials_scopes": parse_json_value(
                row.get("clientCredentialsScopes"),
                "clientCredentialsScopes",
                nullable=True,
            ),
            "user_id": optional_text(
                row.get("userId"), "userId", max_length=64
            ),
            "created_at": require_datetime(
                row.get("createdAt"), "createdAt", fallback_epoch=True
            ),
            "updated_at": require_datetime(
                row.get("updatedAt"), "updatedAt", fallback_epoch=True
            ),
            "name": optional_text(row.get("name"), "name", max_length=255),
            "uri": optional_text(row.get("uri"), "uri"),
            "icon": optional_text(row.get("icon"), "icon"),
            "contacts": parse_json_value(
                row.get("contacts"), "contacts", nullable=True
            ),
            "tos": optional_text(row.get("tos"), "tos"),
            "policy": optional_text(row.get("policy"), "policy"),
            "software_id": optional_text(
                row.get("softwareId"), "softwareId", max_length=255
            ),
            "software_version": optional_text(
                row.get("softwareVersion"), "softwareVersion", max_length=128
            ),
            "software_statement": optional_text(
                row.get("softwareStatement"), "softwareStatement"
            ),
            "redirect_uris": redirect_uris,
            "post_logout_redirect_uris": parse_json_value(
                row.get("postLogoutRedirectUris"),
                "postLogoutRedirectUris",
                nullable=True,
            ),
            "backchannel_logout_uri": optional_text(
                row.get("backchannelLogoutUri"), "backchannelLogoutUri"
            ),
            "backchannel_logout_session_required": optional_bool(
                row.get("backchannelLogoutSessionRequired"),
                "backchannelLogoutSessionRequired",
                default=None,
            ),
            "token_endpoint_auth_method": optional_text(
                row.get("tokenEndpointAuthMethod"),
                "tokenEndpointAuthMethod",
                max_length=64,
            ),
            "application_type": optional_text(
                row.get("applicationType"), "applicationType", max_length=64
            ),
            "jwks": parse_json_value(row.get("jwks"), "jwks", nullable=True),
            "jwks_uri": optional_text(row.get("jwksUri"), "jwksUri"),
            "grant_types": parse_json_value(
                row.get("grantTypes"), "grantTypes", nullable=True
            ),
            "response_types": parse_json_value(
                row.get("responseTypes"), "responseTypes", nullable=True
            ),
            "require_pkce": bool(
                optional_bool(row.get("requirePKCE"), "requirePKCE", default=True)
            ),
            "dpop_bound_access_tokens": optional_bool(
                row.get("dpopBoundAccessTokens"), "dpopBoundAccessTokens", default=None
            ),
            "reference_id": optional_text(
                row.get("referenceId"), "referenceId", max_length=255
            ),
            "metadata": parse_json_value(row.get("metadata"), "metadata", nullable=True),
        }

    return _convert_rows(rows, "oauthClient", ctx, convert)


def transform_oauth_resources(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=128, non_empty=True),
            "identifier": require_text(
                row.get("identifier"), "identifier", max_length=2048, non_empty=True
            ),
            "name": require_text(row.get("name"), "name", max_length=255),
            "access_token_ttl": optional_int(
                row.get("accessTokenTtl"), "accessTokenTtl"
            ),
            "refresh_token_ttl": optional_int(
                row.get("refreshTokenTtl"), "refreshTokenTtl"
            ),
            "signing_algorithm": optional_text(
                row.get("signingAlgorithm"), "signingAlgorithm", max_length=32
            ),
            "signing_key_id": optional_text(
                row.get("signingKeyId"), "signingKeyId", max_length=128
            ),
            "allowed_scopes": parse_json_value(
                row.get("allowedScopes"), "allowedScopes", nullable=True
            ),
            "custom_claims": parse_json_value(
                row.get("customClaims"), "customClaims", nullable=True
            ),
            "dpop_bound_access_tokens_required": optional_bool(
                row.get("dpopBoundAccessTokensRequired"),
                "dpopBoundAccessTokensRequired",
                default=None,
            ),
            "disabled": bool(
                optional_bool(row.get("disabled"), "disabled", default=False)
            ),
            "created_at": require_datetime(
                row.get("createdAt"), "createdAt", fallback_epoch=True
            ),
            "updated_at": require_datetime(
                row.get("updatedAt"), "updatedAt", fallback_epoch=True
            ),
            "policy_version": optional_int(row.get("policyVersion"), "policyVersion"),
            "metadata": parse_json_value(row.get("metadata"), "metadata", nullable=True),
        }

    return _convert_rows(rows, "oauthResource", ctx, convert)


def transform_oauth_client_resources(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=128, non_empty=True),
            "client_id": require_text(
                row.get("clientId"), "clientId", max_length=2048, non_empty=True
            ),
            "resource_id": require_text(
                row.get("resourceId"), "resourceId", max_length=2048, non_empty=True
            ),
            "metadata": parse_json_value(row.get("metadata"), "metadata", nullable=True),
            "created_at": require_datetime(
                row.get("createdAt"), "createdAt", fallback_epoch=True
            ),
        }

    return _convert_rows(rows, "oauthClientResource", ctx, convert)


def transform_oauth_consents(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        scopes = parse_json_value(
            row.get("scopes"), "scopes", nullable=False, expect=list
        )
        return {
            "id": require_text(row.get("id"), "id", max_length=128, non_empty=True),
            "client_id": require_text(
                row.get("clientId"), "clientId", max_length=2048, non_empty=True
            ),
            "user_id": optional_text(
                row.get("userId"), "userId", max_length=64
            ),
            "reference_id": optional_text(
                row.get("referenceId"), "referenceId", max_length=255
            ),
            "resources": parse_json_value(
                row.get("resources"), "resources", nullable=True
            ),
            "requested_user_info_claims": parse_json_value(
                row.get("requestedUserInfoClaims"),
                "requestedUserInfoClaims",
                nullable=True,
            ),
            "scopes": scopes,
            "created_at": require_datetime(
                row.get("createdAt"), "createdAt", fallback_epoch=True
            ),
            "updated_at": require_datetime(
                row.get("updatedAt"), "updatedAt", fallback_epoch=True
            ),
        }

    return _convert_rows(rows, "oauthConsent", ctx, convert)


def transform_admin_audit(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "actor_user_id": optional_text(
                row.get("actor_user_id"), "actor_user_id", max_length=64, default=""
            )
            or "",
            "action": require_text(
                row.get("action"), "action", max_length=100, non_empty=True
            ),
            "target_type": require_text(
                row.get("target_type"), "target_type", max_length=64, non_empty=True
            ),
            "target_id": optional_text(
                row.get("target_id"), "target_id", max_length=128, default=""
            )
            or "",
            "detail_json": _validated_json_text(
                row.get("detail_json"), "detail_json", required=False
            ),
            "ip_address": optional_text(
                row.get("ip_address"), "ip_address", max_length=100, default=""
            )
            or "",
            "created_at": require_int(row.get("created_at"), "created_at"),
        }

    return _convert_rows(rows, "admin_audit", ctx, convert)


def transform_idempotency_keys(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "user_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "request_id": require_text(
                row.get("request_id"), "request_id", max_length=255, non_empty=True
            ),
            "tool": require_text(
                row.get("tool"), "tool", max_length=100, non_empty=True
            ),
            "response_json": _validated_json_text(
                row.get("response_json"),
                "response_json",
                required=True,
                allow_pending_sentinel=True,
            ),
            "created_at": require_int(row.get("created_at"), "created_at"),
        }

    return _convert_rows(rows, "idempotency_keys", ctx, convert)


def transform_pending_actions(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "user_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "action": require_text(
                row.get("action"), "action", max_length=100, non_empty=True
            ),
            "payload_json": _validated_json_text(
                row.get("payload_json"), "payload_json", required=True
            ),
            "expires_at": require_int(row.get("expires_at"), "expires_at"),
            "consumed_at": optional_int(row.get("consumed_at"), "consumed_at"),
        }

    return _convert_rows(rows, "pending_actions", ctx, convert)


def transform_mcp_audit(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": require_text(row.get("id"), "id", max_length=64, non_empty=True),
            "user_id": require_text(
                row.get("user_id"), "user_id", max_length=64, non_empty=True
            ),
            "client_id": optional_text(
                row.get("client_id"), "client_id", max_length=2048
            ),
            "tool": require_text(
                row.get("tool"), "tool", max_length=100, non_empty=True
            ),
            "args_json": _validated_json_text(
                row.get("args_json"), "args_json", required=True
            ),
            "result_summary": optional_text(
                row.get("result_summary"), "result_summary"
            ),
            "before_json": _validated_json_text(
                row.get("before_json"), "before_json", required=False
            ),
            "after_json": _validated_json_text(
                row.get("after_json"), "after_json", required=False
            ),
            "created_at": require_int(row.get("created_at"), "created_at"),
        }

    return _convert_rows(rows, "mcp_audit", ctx, convert)


def transform_rate_limits(
    rows: list[dict[str, Any]], ctx: TransformContext
) -> list[dict[str, Any]]:
    def convert(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "key": require_text(
                row.get("key"), "key", max_length=255, non_empty=True
            ),
            "attempts15": require_int(row.get("attempts15"), "attempts15"),
            "window15_start": require_int(row.get("window15_start"), "window15_start"),
            "attempts60": require_int(row.get("attempts60"), "attempts60"),
            "window60_start": require_int(row.get("window60_start"), "window60_start"),
            "attempts1440": require_int(row.get("attempts1440"), "attempts1440"),
            "window1440_start": require_int(
                row.get("window1440_start"), "window1440_start"
            ),
            "blocked_until": require_int(row.get("blocked_until"), "blocked_until"),
            "updated_at": require_int(row.get("updated_at"), "updated_at"),
        }

    return _convert_rows(rows, "rate_limits", ctx, convert)


def _check_duplicates(
    ctx: TransformContext,
    source_table: str,
    records: list[dict[str, Any]],
    key_fn: Callable[[dict[str, Any]], Any],
    code: str = "duplicate_key",
) -> None:
    seen: set[Any] = set()
    duplicates: set[Any] = set()
    for record in records:
        key = key_fn(record)
        if key in seen and key not in duplicates:
            duplicates.add(key)
            ctx.issue(
                source_table,
                code,
                f"duplicate key detected ({len(duplicates)} duplicate group(s) so far)",
            )
        seen.add(key)


def validate_references_and_uniqueness(
    records: dict[str, list[dict[str, Any]]],
    account_user_refs: list[tuple[int, str]],
    ctx: TransformContext,
) -> None:
    users = {row["id"] for row in records["accounts_user"]}
    exercises = {row["id"] for row in records["training_exercises"]}
    workouts = {row["id"] for row in records["training_workouts"]}
    muscle_groups = {row["id"] for row in records["training_muscle_groups"]}
    equipment = {row["id"] for row in records["training_equipment"]}
    categories = {row["id"] for row in records["training_exercise_categories"]}
    targets = {row["id"] for row in records["training_exercise_targets"]}
    foods = {row["id"] for row in records["nutrition_food_items"]}
    meals = {row["id"] for row in records["nutrition_meals"]}
    client_ids = {row["client_id"] for row in records["oauth_client"]}
    resource_ids = {row["identifier"] for row in records["oauth_resource"]}

    for index, user_id in account_user_refs:
        if user_id not in users:
            ctx.issue(
                "account",
                "orphan_reference",
                f"row {index + 1}: userId references a missing user",
            )

    for row in records["accounts_approval"]:
        if row["user_id"] not in users:
            ctx.issue("user_approval", "orphan_reference", "user_id references a missing user")

    for row in records["training_exercises"]:
        if row["primary_muscle_group_id"] not in muscle_groups:
            ctx.issue("exercises", "orphan_reference", "primary_muscle_group_id references a missing group")
        if row["equipment_id"] not in equipment:
            ctx.issue("exercises", "orphan_reference", "equipment_id references missing equipment")
        if row["category_id"] not in categories:
            ctx.issue("exercises", "orphan_reference", "category_id references a missing category")
        if row["target_id"] is not None and row["target_id"] not in targets:
            ctx.issue("exercises", "orphan_reference", "target_id references a missing target")
        if row["owner_id"] is not None and row["owner_id"] not in users:
            ctx.issue("exercises", "orphan_owner", "owner_id references a missing user")

    for row in records["training_exercise_aliases"]:
        if row["exercise_id"] not in exercises:
            ctx.issue("exercise_aliases", "orphan_reference", "exercise_id references a missing exercise")
        if row["user_id"] is not None and row["user_id"] not in users:
            ctx.issue("exercise_aliases", "orphan_owner", "user_id references a missing user")

    for row in records["training_exercise_secondary_muscles"]:
        if row["exercise_id"] not in exercises:
            ctx.issue("exercise_secondary_muscle_groups", "orphan_reference", "exercise_id references a missing exercise")
        if row["muscle_group_id"] not in muscle_groups:
            ctx.issue("exercise_secondary_muscle_groups", "orphan_reference", "muscle_group_id references a missing group")

    for row in records["training_workouts"]:
        if row["user_id"] not in users:
            ctx.issue("workouts", "orphan_owner", "user_id references a missing user")

    for row in records["training_workout_exercises"]:
        if row["workout_id"] not in workouts:
            ctx.issue("workout_exercises", "orphan_reference", "workout_id references a missing workout")
        if row["exercise_id"] not in exercises:
            ctx.issue("workout_exercises", "orphan_reference", "exercise_id references a missing exercise")

    for row in records["training_workout_sets"]:
        if row["workout_id"] not in workouts:
            ctx.issue("sets", "orphan_reference", "workout_id references a missing workout")
        if row["exercise_id"] not in exercises:
            ctx.issue("sets", "orphan_reference", "exercise_id references a missing exercise")

    for row in records["training_user_profiles"]:
        if row["user_id"] not in users:
            # Profiles have no foreign key in the new schema and are unreachable
            # for a missing user, but preserving the row keeps the snapshot lossless.
            ctx.warn(
                "user_profiles",
                "orphan_owner_preserved",
                "user_id references a missing user; profile preserved",
            )

    for row in records["nutrition_food_items"]:
        if row["owner_id"] not in users:
            ctx.issue("food_items", "orphan_owner", "owner_id references a missing user")

    for row in records["nutrition_meals"]:
        if row["owner_id"] not in users:
            ctx.issue("meals", "orphan_owner", "owner_id references a missing user")

    for row in records["nutrition_meal_items"]:
        if row["meal_id"] not in meals:
            ctx.issue("meal_items", "orphan_reference", "meal_id references a missing meal")
        if row["food_id"] not in foods:
            ctx.issue("meal_items", "orphan_reference", "food_item_id references a missing food item")

    for row in records["oauth_client"]:
        if row["user_id"] is not None and row["user_id"] not in users:
            ctx.issue("oauthClient", "orphan_owner", "userId references a missing user")
    for row in records["oauth_client_resource"]:
        if row["client_id"] not in client_ids:
            ctx.issue("oauthClientResource", "orphan_reference", "clientId references a missing client")
        if row["resource_id"] not in resource_ids:
            ctx.issue("oauthClientResource", "orphan_reference", "resourceId references a missing resource")
    for row in records["oauth_consent"]:
        if row["client_id"] not in client_ids:
            ctx.issue("oauthConsent", "orphan_reference", "clientId references a missing client")
        if row["user_id"] is not None and row["user_id"] not in users:
            ctx.issue("oauthConsent", "orphan_owner", "userId references a missing user")

    for row in records["accounts_admin_audit"]:
        if row["actor_user_id"] and row["actor_user_id"] not in users:
            # Audit history deliberately outlives deleted accounts and the new
            # schema stores actor_user_id as historical text, not a foreign key.
            ctx.warn(
                "admin_audit",
                "orphan_actor_preserved",
                "actor_user_id references a missing user; audit row preserved",
            )
    for table_name, source_table in (
        ("mcp_idempotency_keys", "idempotency_keys"),
        ("mcp_pending_actions", "pending_actions"),
        ("mcp_audit", "mcp_audit"),
    ):
        for row in records[table_name]:
            if row["user_id"] not in users:
                ctx.issue(source_table, "orphan_owner", "user_id references a missing user")

    # Primary and new-schema unique constraints.
    _check_duplicates(ctx, "user", records["accounts_user"], lambda r: r["id"])
    _check_duplicates(ctx, "user", records["accounts_user"], lambda r: r["email"])
    _check_duplicates(
        ctx, "user", records["accounts_user"], lambda r: r["email"].strip().lower()
    )
    _check_duplicates(
        ctx, "user_approval", records["accounts_approval"], lambda r: r["user_id"]
    )
    for key, source_table in (
        ("training_muscle_groups", "muscle_groups"),
        ("training_equipment", "equipment"),
        ("training_exercise_categories", "exercise_categories"),
        ("training_exercise_targets", "exercise_targets"),
        ("training_workouts", "workouts"),
        ("nutrition_food_items", "food_items"),
        ("nutrition_meals", "meals"),
        ("oauth_client", "oauthClient"),
        ("oauth_resource", "oauthResource"),
        ("oauth_client_resource", "oauthClientResource"),
        ("oauth_consent", "oauthConsent"),
        ("accounts_admin_audit", "admin_audit"),
        ("mcp_pending_actions", "pending_actions"),
        ("mcp_audit", "mcp_audit"),
        ("accounts_rate_limit", "rate_limits"),
    ):
        id_key = "identifier" if key == "oauth_resource" else (
            "key" if key == "accounts_rate_limit" else "id"
        )
        _check_duplicates(ctx, source_table, records[key], lambda r, id_key=id_key: r[id_key])
    _check_duplicates(
        ctx,
        "oauthClient",
        records["oauth_client"],
        lambda r: r["client_id"],
    )
    _check_duplicates(
        ctx,
        "exercises",
        records["training_exercises"],
        lambda r: r["id"],
    )
    # dataset_id uniqueness ignores NULL values.
    seen_datasets: set[str] = set()
    for row in records["training_exercises"]:
        if row["dataset_id"] is None:
            continue
        if row["dataset_id"] in seen_datasets:
            ctx.issue("exercises", "duplicate_dataset_id", "duplicate non-null dataset_id")
        seen_datasets.add(row["dataset_id"])
    _check_duplicates(
        ctx, "exercise_aliases", records["training_exercise_aliases"], lambda r: r["id"]
    )
    # New alias partial unique constraints.
    seen_global_aliases: set[tuple[str, str]] = set()
    seen_user_aliases: set[tuple[str, str, str]] = set()
    for row in records["training_exercise_aliases"]:
        if row["user_id"] is None:
            key = (row["exercise_id"], row["normalized_alias"])
            if key in seen_global_aliases:
                ctx.issue("exercise_aliases", "duplicate_alias", "duplicate global alias")
            seen_global_aliases.add(key)
        else:
            key = (row["exercise_id"], row["normalized_alias"], row["user_id"])
            if key in seen_user_aliases:
                ctx.issue("exercise_aliases", "duplicate_alias", "duplicate user alias")
            seen_user_aliases.add(key)
    _check_duplicates(
        ctx,
        "exercise_secondary_muscle_groups",
        records["training_exercise_secondary_muscles"],
        lambda r: (r["exercise_id"], r["muscle_group_id"]),
    )
    _check_duplicates(
        ctx, "workout_exercises", records["training_workout_exercises"], lambda r: r["id"]
    )
    _check_duplicates(
        ctx,
        "workout_exercises",
        records["training_workout_exercises"],
        lambda r: (r["workout_id"], r["exercise_id"]),
    )
    _check_duplicates(ctx, "sets", records["training_workout_sets"], lambda r: r["id"])
    _check_duplicates(
        ctx, "user_profiles", records["training_user_profiles"], lambda r: r["user_id"]
    )
    _check_duplicates(
        ctx,
        "food_items",
        records["nutrition_food_items"],
        lambda r: (r["owner_id"], r["normalized_name"]),
    )
    _check_duplicates(ctx, "meals", records["nutrition_meals"], lambda r: r["id"])
    _check_duplicates(
        ctx, "meal_items", records["nutrition_meal_items"], lambda r: r["id"]
    )
    active_meal_food: set[tuple[str, str]] = set()
    for row in records["nutrition_meal_items"]:
        if row["deleted_at"] is not None:
            continue
        key = (row["meal_id"], row["food_id"])
        if key in active_meal_food:
            ctx.issue("meal_items", "duplicate_active_food", "duplicate active food in meal")
        active_meal_food.add(key)
    _check_duplicates(
        ctx,
        "oauthClientResource",
        records["oauth_client_resource"],
        lambda r: (r["client_id"], r["resource_id"]),
    )
    _check_duplicates(
        ctx,
        "idempotency_keys",
        records["mcp_idempotency_keys"],
        lambda r: (r["user_id"], r["request_id"]),
    )
    _check_duplicates(
        ctx, "rate_limits", records["accounts_rate_limit"], lambda r: r["key"]
    )


def build_source_records(
    raw_tables: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, list[dict[str, Any]]], TransformContext]:
    ctx = TransformContext()
    credentials, account_user_refs = _parse_credential_accounts(
        raw_tables["account"], ctx
    )
    records: dict[str, list[dict[str, Any]]] = {
        "accounts_user": transform_users(raw_tables["user"], credentials, ctx),
        "accounts_approval": transform_approvals(raw_tables["user_approval"], ctx),
        "training_muscle_groups": transform_muscle_groups(
            raw_tables["muscle_groups"], ctx
        ),
        "training_equipment": transform_equipment(raw_tables["equipment"], ctx),
        "training_exercise_categories": transform_categories(
            raw_tables["exercise_categories"], ctx
        ),
        "training_exercise_targets": transform_targets(
            raw_tables["exercise_targets"], ctx
        ),
        "training_exercises": transform_exercises(raw_tables["exercises"], ctx),
        "training_exercise_aliases": transform_aliases(
            raw_tables["exercise_aliases"], ctx
        ),
        "training_exercise_secondary_muscles": transform_secondary_muscles(
            raw_tables["exercise_secondary_muscle_groups"], ctx
        ),
        "training_workouts": transform_workouts(raw_tables["workouts"], ctx),
        "training_workout_exercises": transform_workout_exercises(
            raw_tables["workout_exercises"], ctx
        ),
        "training_workout_sets": transform_sets(raw_tables["sets"], ctx),
        "training_user_profiles": transform_profiles(raw_tables["user_profiles"], ctx),
        "nutrition_food_items": transform_food_items(raw_tables["food_items"], ctx),
        "nutrition_meals": transform_meals(raw_tables["meals"], ctx),
        "nutrition_meal_items": transform_meal_items(raw_tables["meal_items"], ctx),
        "oauth_client": transform_oauth_clients(raw_tables["oauthClient"], ctx),
        "oauth_resource": transform_oauth_resources(
            raw_tables["oauthResource"], ctx
        ),
        "oauth_client_resource": transform_oauth_client_resources(
            raw_tables["oauthClientResource"], ctx
        ),
        "oauth_consent": transform_oauth_consents(raw_tables["oauthConsent"], ctx),
        "accounts_admin_audit": transform_admin_audit(
            raw_tables["admin_audit"], ctx
        ),
        "mcp_idempotency_keys": transform_idempotency_keys(
            raw_tables["idempotency_keys"], ctx
        ),
        "mcp_pending_actions": transform_pending_actions(
            raw_tables["pending_actions"], ctx
        ),
        "mcp_audit": transform_mcp_audit(raw_tables["mcp_audit"], ctx),
        "accounts_rate_limit": transform_rate_limits(raw_tables["rate_limits"], ctx),
    }
    validate_references_and_uniqueness(records, account_user_refs, ctx)
    return records, ctx


def summary_from_records(records: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    users = records["accounts_user"]
    return {
        "roles": dict(sorted(Counter(row["role"] for row in users).items())),
        "approvals": dict(
            sorted(Counter(row["status"] for row in records["accounts_approval"]).items())
        ),
        "banned_users": sum(1 for row in users if row["banned"]),
        "deleted_counts": {
            "workouts": sum(
                1 for row in records["training_workouts"] if row["deleted_at"] is not None
            ),
            "sets": sum(
                1 for row in records["training_workout_sets"] if row["deleted_at"] is not None
            ),
            "meals": sum(
                1 for row in records["nutrition_meals"] if row["deleted_at"] is not None
            ),
            "meal_items": sum(
                1 for row in records["nutrition_meal_items"] if row["deleted_at"] is not None
            ),
            "food_items_inactive": sum(
                1 for row in records["nutrition_food_items"] if not row["is_active"]
            ),
            "exercises_inactive": sum(
                1 for row in records["training_exercises"] if not row["is_active"]
            ),
            "custom_exercises": sum(
                1 for row in records["training_exercises"] if row["is_custom"]
            ),
        },
        "oauth": {
            "clients": len(records["oauth_client"]),
            "clients_disabled": sum(
                1 for row in records["oauth_client"] if row["disabled"]
            ),
            "resources": len(records["oauth_resource"]),
            "resources_disabled": sum(
                1 for row in records["oauth_resource"] if row["disabled"]
            ),
            "client_resources": len(records["oauth_client_resource"]),
            "consents": len(records["oauth_consent"]),
        },
    }
