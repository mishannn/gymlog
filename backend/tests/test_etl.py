"""SQLite-based tests for the legacy Go -> Django ETL command."""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import sqlite3
import unicodedata
from io import StringIO
from pathlib import Path

import pytest
from argon2.low_level import Type, hash_secret_raw
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client

from apps.accounts.models import AdminAudit, Approval, RateLimit, Session, User
from apps.etl.management.commands.import_legacy import Command as ImportLegacyCommand
from apps.mcp_api import services as mcp_services
from apps.mcp_api.models import IdempotencyKey, McpAudit, PendingAction
from apps.nutrition.models import FoodItem, Meal, MealItem
from apps.oauth import services as oauth_services
from apps.oauth.models import (
    OAuthAccessToken,
    OAuthAuthorizationCode,
    OAuthClient,
    OAuthClientResource,
    OAuthConsent,
    OAuthJWK,
    OAuthRefreshToken,
    OAuthResource,
)
from apps.sync_api import services as sync_services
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

pytestmark = pytest.mark.django_db

MIGRATIONS_DIR = Path(__file__).resolve().parent / "fixtures" / "legacy_sqlite"
ARGON_PASSWORD = "argon-pass-123"
SCRYPT_PASSWORD = "scrypt-pass-123"


def _raw_argon_hash(password: str) -> str:
    salt = b"0123456789abcdef"
    key = hash_secret_raw(
        secret=password.encode(),
        salt=salt,
        time_cost=2,
        memory_cost=19456,
        parallelism=1,
        hash_len=32,
        type=Type.ID,
    )
    encoded_salt = base64.b64encode(salt).decode().rstrip("=")
    encoded_key = base64.b64encode(key).decode().rstrip("=")
    return f"$argon2id$v=19$m=19456,t=2,p=1${encoded_salt}${encoded_key}"


def _raw_scrypt_hash(password: str, salt: str = "00112233445566778899aabbccddeeff") -> str:
    key = hashlib.scrypt(
        unicodedata.normalize("NFKC", password).encode(),
        salt=salt.encode(),
        n=16384,
        r=16,
        p=1,
        dklen=64,
        maxmem=64 * 1024 * 1024,
    )
    return salt + ":" + key.hex()


def _apply_legacy_sqlite_schema(connection: sqlite3.Connection) -> None:
    for name in (
        "00001_init.sql",
        "00002_nutrition.sql",
        "00003_food_calories.sql",
        "00004_food_macros.sql",
    ):
        sql = (MIGRATIONS_DIR / name).read_text(encoding="utf-8")
        up = sql.split("-- +goose Down", 1)[0]
        connection.executescript(up)


def _build_legacy_sqlite(path: Path) -> Path:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        _apply_legacy_sqlite_schema(connection)

        users = [
            ("u_admin", "Admin", "admin@example.com", 1, "https://img/admin.png",
             "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", "admin", 0, None, None),
            ("u_argon", "Argon User", "argon@example.com", 1, None,
             "2026-02-01T10:30:00+03:00", "2026-02-02T10:30:00.123456+03:00",
             "user", 0, None, None),
            ("u_scrypt", "Scrypt User", "scrypt@example.com", 0, "avatar.png",
             "2026-03-01 12:00:00", "2026-03-01 12:05:00", "user", 0, None, None),
            ("u_pending", "Pending User", "pending@example.com", 0, None,
             "2026-03-02T00:00:00Z", "2026-03-02T00:00:00Z", "user", 1,
             "Pending administrator approval.", None),
            ("u_rejected", "Rejected User", "rejected@example.com", 0, None,
             "2026-03-03T00:00:00Z", "2026-03-03T00:00:00Z", "user", 1,
             "Registration rejected.", None),
            ("u_banned", "Banned User", "banned@example.com", 1, None,
             "2026-03-04T00:00:00Z", "2026-03-04T00:00:00Z", "user", 1,
             "Banned reason", "2027-01-01T00:00:00Z"),
        ]
        connection.executemany(
            'INSERT INTO "user" (id, name, email, "emailVerified", image, '
            '"createdAt", "updatedAt", role, banned, "banReason", "banExpires") '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            users,
        )

        argon_hash = _raw_argon_hash(ARGON_PASSWORD)
        scrypt_hash = _raw_scrypt_hash(SCRYPT_PASSWORD)
        accounts = [
            ("acc-admin", "u_admin", "credential", "u_admin", None, None, None,
             None, None, None, argon_hash,
             "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"),
            ("acc-argon", "u_argon", "credential", "u_argon", None, None, None,
             None, None, None, argon_hash,
             "2026-02-01T07:30:00Z", "2026-02-01T07:30:00Z"),
            ("acc-argon-github", "u_argon", "github", "u_argon", "old-access",
             "old-refresh", "old-id", "2026-01-01T00:00:00Z",
             "2026-01-01T00:00:00Z", "read", None,
             "2026-02-01T07:30:00Z", "2026-02-01T07:30:00Z"),
            ("acc-scrypt", "u_scrypt", "credential", "u_scrypt", None, None, None,
             None, None, None, scrypt_hash,
             "2026-03-01T12:00:00Z", "2026-03-01T12:05:00Z"),
            ("acc-pending", "u_pending", "credential", "u_pending", None, None, None,
             None, None, None, None,
             "2026-03-02T00:00:00Z", "2026-03-02T00:00:00Z"),
        ]
        connection.executemany(
            'INSERT INTO account (id, "accountId", "providerId", "userId", '
            '"accessToken", "refreshToken", "idToken", "accessTokenExpiresAt", '
            '"refreshTokenExpiresAt", scope, password, "createdAt", "updatedAt") '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            accounts,
        )

        approvals = [
            ("u_admin", "approved", 1700000000000, 1700000001000, "u_admin", ""),
            ("u_argon", "approved", 1700000002000, 1700000003000, "u_admin", ""),
            ("u_scrypt", "approved", 1700000004000, 1700000005000, "u_admin", ""),
            ("u_pending", "pending", 1700000006000, None, None, None),
            ("u_rejected", "rejected", 1700000007000, 1700000008000, "u_admin", "Nope"),
            ("u_banned", "approved", 1700000009000, 1700000010000, "u_admin", ""),
        ]
        connection.executemany(
            "INSERT INTO user_approval (user_id, status, requested_at, reviewed_at, "
            "reviewed_by, note) VALUES (?, ?, ?, ?, ?, ?)",
            approvals,
        )

        connection.execute(
            'INSERT INTO session (id, "expiresAt", token, "createdAt", "updatedAt", '
            '"ipAddress", "userAgent", "userId", "impersonatedBy") '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            ("s-old", "2099-01-01T00:00:00Z", "legacy-cookie-token",
             "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "1.2.3.4",
             "legacy-agent", "u_argon", None),
        )
        connection.execute(
            "INSERT INTO verification (id, identifier, value, \"expiresAt\", "
            "\"createdAt\", \"updatedAt\") VALUES (?, ?, ?, ?, ?, ?)",
            ("ver-1", "argon@example.com", "code", "2099-01-01T00:00:00Z",
             "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        connection.execute(
            'INSERT INTO jwks (id, "publicKey", "privateKey", "createdAt", '
            '"expiresAt", alg, crv) VALUES (?, ?, ?, ?, ?, ?, ?)',
            ("old-jwk", "PUBLIC", "PRIVATE", "2026-01-01T00:00:00Z", None,
             "RS256", "RSA"),
        )

        connection.execute(
            'INSERT INTO "oauthClient" (id, "clientId", "clientSecret", '
            '"clientDiscoveryId", disabled, "skipConsent", "enableEndSession", '
            '"subjectType", scopes, "clientCredentialsScopes", "userId", "createdAt", '
            '"updatedAt", name, uri, icon, contacts, tos, policy, "softwareId", '
            '"softwareVersion", "softwareStatement", "redirectUris", '
            '"postLogoutRedirectUris", "backchannelLogoutUri", '
            '"backchannelLogoutSessionRequired", "tokenEndpointAuthMethod", '
            '"applicationType", jwks, "jwksUri", "grantTypes", "responseTypes", '
            '"requirePKCE", "dpopBoundAccessTokens", "referenceId", metadata) '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
            "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "oc-spa", "client_gymlog_spa", None, None, 0, 1, 1, "public",
                json.dumps(["openid", "profile", "email", "offline_access",
                            "gymlog:read", "gymlog:write"]),
                None, None, "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z",
                "Gymlog SPA", "https://app.example", "https://app.example/icon.png",
                json.dumps(["mailto:admin@example.com"]), "tos", "policy", "sw",
                "1.0", "stmt",
                json.dumps([
                    "https://app.example/callback",
                    "http://localhost:5173/oauth/callback",
                ]),
                json.dumps(["https://app.example/"]), "https://app.example/bc", 0,
                "none", "web", json.dumps({"keys": []}),
                "https://app.example/jwks",
                json.dumps(["authorization_code", "refresh_token"]),
                json.dumps(["code"]), 1, 0, "ref-spa",
                json.dumps({"z": 2, "a": 1}),
            ),
        )
        connection.execute(
            'INSERT INTO "oauthClient" (id, "clientId", disabled, "skipConsent", '
            '"userId", "redirectUris", name, "tokenEndpointAuthMethod", '
            '"applicationType", "grantTypes", "responseTypes", "requirePKCE", '
            'metadata, "createdAt", "updatedAt") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (
                "oc-agent", "client_gymlog_agent", 1, 0, "u_admin",
                json.dumps(["https://agent.example/callback"]), "Gymlog Agent",
                "none", "native", json.dumps(["authorization_code"]),
                json.dumps(["code"]), 0, None, None, None,
            ),
        )
        connection.execute(
            'INSERT INTO "oauthResource" (id, identifier, name, "accessTokenTtl", '
            '"refreshTokenTtl", "signingAlgorithm", "signingKeyId", "allowedScopes", '
            '"customClaims", "dpopBoundAccessTokensRequired", disabled, "createdAt", '
            '"updatedAt", "policyVersion", metadata) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (
                "res-mcp", "https://gymlog.example/mcp", "Gymlog MCP", 3600,
                2592000, "RS256", "old-jwk",
                json.dumps(["gymlog:read", "gymlog:write"]),
                json.dumps({"tenant": "x"}), 0, 0, "2026-01-01T00:00:00Z",
                "2026-01-02T00:00:00Z", 1, json.dumps({"b": 2, "a": 1}),
            ),
        )
        connection.execute(
            'INSERT INTO "oauthResource" (id, identifier, name, "accessTokenTtl", '
            '"refreshTokenTtl", "allowedScopes", disabled, "createdAt", "updatedAt", '
            '"policyVersion") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            ("res-api", "https://gymlog.example/api", "Gymlog sync API", 3600,
             2592000, json.dumps(["gymlog:read", "gymlog:write"]), 1,
             "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", 1),
        )
        connection.executemany(
            'INSERT INTO "oauthClientResource" (id, "clientId", "resourceId", '
            'metadata, "createdAt") VALUES (?, ?, ?, ?, ?)',
            [
                ("ocr-1", "client_gymlog_spa", "https://gymlog.example/mcp",
                 json.dumps({"linked": True}), "2026-01-03T00:00:00Z"),
                ("ocr-2", "client_gymlog_spa", "https://gymlog.example/api",
                 None, "2026-01-03T00:00:00Z"),
                ("ocr-3", "client_gymlog_agent", "https://gymlog.example/mcp",
                 None, "2026-01-03T00:00:00Z"),
            ],
        )
        connection.executemany(
            'INSERT INTO "oauthConsent" (id, "clientId", "userId", "referenceId", '
            'resources, "requestedUserInfoClaims", scopes, "createdAt", "updatedAt") '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("consent-1", "client_gymlog_spa", "u_argon", "ref",
                 json.dumps(["https://gymlog.example/mcp"]),
                 json.dumps({"email": True}),
                 json.dumps(["openid", "gymlog:read", "gymlog:write"]),
                 "2026-01-04T00:00:00Z", "2026-01-04T00:00:00Z"),
                ("consent-2", "client_gymlog_agent", None, None, None, None,
                 json.dumps(["gymlog:read"]),
                 "2026-01-04T00:00:00Z", "2026-01-04T00:00:00Z"),
            ],
        )

        connection.execute(
            'INSERT INTO "oauthRefreshToken" (id, token, "clientId", "sessionId", '
            '"userId", "expiresAt", "createdAt", scopes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            ("rt-old", "refresh-token-hash", "client_gymlog_spa", "s-old",
             "u_argon", "2099-01-01T00:00:00Z", "2026-01-01T00:00:00Z",
             json.dumps(["gymlog:read"])),
        )
        connection.execute(
            'INSERT INTO "oauthAccessToken" (id, token, "clientId", "sessionId", '
            '"userId", "refreshId", "expiresAt", "createdAt", scopes) '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("at-old", "legacy-jwt", "client_gymlog_spa", "s-old", "u_argon",
             "rt-old", "2099-01-01T00:00:00Z", "2026-01-01T00:00:00Z",
             json.dumps(["gymlog:read"])),
        )
        connection.execute(
            'INSERT INTO oauth_authorization_codes (id, "clientId", "userId", '
            '"sessionId", "redirectUri", scopes, "codeChallenge", '
            '"codeChallengeMethod", "expiresAt", "createdAt") '
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("code-old", "client_gymlog_spa", "u_argon", "s-old",
             "https://app.example/callback", json.dumps(["openid"]), "challenge",
             "S256", "2099-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        connection.execute(
            'INSERT INTO "oauthClientAssertion" (id, "expiresAt") VALUES (?, ?)',
            ("assert-old", "2099-01-01T00:00:00Z"),
        )

        connection.executemany(
            "INSERT INTO muscle_groups (id, label_ru, label_en, hint_ru, sort_order, "
            "growth_base, size_weight) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("mg-chest", "Грудь", "Chest", "hint", 1, 10, 1.2),
                ("mg-back", "Спина", "Back", None, 2, None, None),
            ],
        )
        connection.executemany(
            "INSERT INTO equipment (id, label_ru, label_en, kind, sort_order) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                ("eq-barbell", "Штанга", "Barbell", "free", 1),
                ("eq-bodyweight", "Своё тело", "Bodyweight", "body", 2),
            ],
        )
        connection.executemany(
            "INSERT INTO exercise_categories (id, label_ru, label_en, sort_order) "
            "VALUES (?, ?, ?, ?)",
            [("cat-chest", "Грудь", "Chest", 1), ("cat-back", "Спина", "Back", 2)],
        )
        connection.executemany(
            "INSERT INTO exercise_targets (id, label_ru, label_en) VALUES (?, ?, ?)",
            [("tgt-pecs", "Грудь", "Pectorals"), ("tgt-lats", "Широчайшие", "Lats")],
        )
        connection.executemany(
            "INSERT INTO exercises (id, dataset_id, owner_id, name_en, name_ru, "
            "search_text, primary_muscle_group_id, equipment_id, category_id, "
            "target_id, instructions_ru, media_url, attribution, is_custom, "
            "is_active, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("ex-bench", "0025", None, "barbell bench press",
                 "Жим штанги лёжа", "barbell bench press жим штанги лёжа",
                 "mg-chest", "eq-barbell", "cat-chest", "tgt-pecs",
                 json.dumps(["Шаг 1", "Шаг 2"]), "https://cdn/x.jpg", "dataset",
                 0, 1, 1000, 2000),
                ("ex-custom", None, "u_argon", "My Lift", "Моё упражнение",
                 "my lift моё упражнение", "mg-back", "eq-bodyweight",
                 "cat-back", None, json.dumps(["Делай"]), None, None, 1, 1,
                 3000, 4000),
                ("ex-custom-inactive", None, "u_scrypt", "Old Lift",
                 "Старое упражнение", "old lift", "mg-back", "eq-bodyweight",
                 "cat-back", "tgt-lats", None, None, None, 1, 0, 5000, 6000),
            ],
        )
        connection.executemany(
            "INSERT INTO exercise_aliases (id, exercise_id, alias, normalized_alias, "
            "locale, user_id, source) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("al-1", "ex-bench", "bench", "bench", "en", None, "dataset"),
                ("al-2", "ex-bench", "жим", "жим", "ru", None, "dataset"),
                ("al-3", "ex-custom", "my lift", "my lift", "en", "u_argon",
                 "custom"),
            ],
        )
        connection.executemany(
            "INSERT INTO exercise_secondary_muscle_groups (exercise_id, "
            "muscle_group_id, position) VALUES (?, ?, ?)",
            [("ex-bench", "mg-back", 1), ("ex-custom", "mg-chest", 1)],
        )

        connection.executemany(
            "INSERT INTO workouts (id, user_id, date, start_time, end_time, note, "
            "created_at, updated_at, deleted_at, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("w-active", "u_argon", "2026-04-01", "18:00", "19:00", "good",
                 10000, 11000, None, "web"),
                ("w-deleted", "u_argon", "2026-04-02", None, None, None,
                 12000, 13000, 13000, "web"),
                ("w-other", "u_scrypt", "2026-04-03", None, None, None,
                 14000, 14000, None, "sync"),
            ],
        )
        connection.executemany(
            "INSERT INTO workout_exercises (id, workout_id, exercise_id, position, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("we-1", "w-active", "ex-bench", 1, 10001, 10002),
                ("we-2", "w-active", "ex-custom", 2, 10003, 10004),
                ("we-3", "w-deleted", "ex-bench", 1, 12001, 12002),
            ],
        )
        connection.executemany(
            "INSERT INTO sets (id, workout_id, exercise_id, position, weight_kg, "
            "reps, created_at, updated_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("set-1", "w-active", "ex-bench", 1, 80.5, 5, 10005, 10006, None),
                ("set-2", "w-active", "ex-bench", 2, 82.5, 3, 10007, 10008, None),
                ("set-3", "w-active", "ex-custom", 1, 0.0, 10, 10009, 10010, None),
                ("set-del", "w-active", "ex-bench", 3, 60.0, 8, 10011, 10012, 10012),
            ],
        )
        connection.executemany(
            "INSERT INTO user_profiles (user_id, timezone, units, experience, mode, "
            "days_per_week, focus_groups, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("u_argon", "Europe/Moscow", "metric", "intermediate", "growth", 4,
                 json.dumps(["chest", "back"]), 20000, 21000),
                ("u_scrypt", "UTC", "metric", "beginner", "maintain", 3, "[]",
                 20001, 20001),
            ],
        )
        connection.executemany(
            "INSERT INTO food_items (id, owner_id, name, normalized_name, "
            "default_unit, is_active, created_at, updated_at, calories, protein, "
            "fat, carbs) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("food-1", "u_argon", "Oats", "oats", "g", 1, 30000, 31000,
                 389.0, 16.9, 6.9, 66.3),
                ("food-2", "u_argon", "Water", "water", "ml", 1, 30001, 30001,
                 None, None, None, None),
                ("food-3", "u_argon", "Old Food", "old food", "pcs", 0, 30002,
                 32002, 100.0, None, 1.5, None),
                ("food-4", "u_scrypt", "Bread", "bread", "g", 1, 30003, 30003,
                 265.0, 9.0, 3.2, 49.0),
            ],
        )
        connection.executemany(
            "INSERT INTO meals (id, user_id, date, time, meal_type, note, "
            "created_at, updated_at, deleted_at, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("meal-1", "u_argon", "2026-04-01", "08:30", "breakfast", "Morning",
                 40000, 41000, None, "web"),
                ("meal-del", "u_argon", "2026-04-02", None, "lunch", None,
                 42000, 43000, 43000, "sync"),
                ("meal-2", "u_scrypt", "2026-04-03", "12:00", "snack", None,
                 44000, 44000, None, "web"),
            ],
        )
        connection.executemany(
            "INSERT INTO meal_items (id, meal_id, food_item_id, position, amount, "
            "unit, created_at, updated_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("mi-1", "meal-1", "food-1", 1, 80.0, "g", 40001, 40002, None),
                ("mi-2", "meal-1", "food-2", 2, 250.0, "ml", 40003, 40004, None),
                ("mi-del", "meal-1", "food-3", 3, 1.0, "pcs", 40005, 40006, 40006),
                ("mi-reused", "meal-1", "food-3", 4, 2.0, "pcs", 40007, 40008, None),
                ("mi-meal2", "meal-del", "food-1", 1, 50.0, "g", 43001, 43002, None),
            ],
        )

        connection.executemany(
            "INSERT INTO admin_audit (id, actor_user_id, action, target_type, "
            "target_id, detail_json, ip_address, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("audit-1", "u_admin", "user.ban", "user", "u_banned",
                 '{"reason": "spam", "nested": {"b": 2, "a": 1}}',
                 "127.0.0.1", 50000),
                ("audit-2", None, "system.something", "system", None, None, None,
                 50001),
            ],
        )
        connection.executemany(
            "INSERT INTO idempotency_keys (user_id, request_id, tool, response_json, "
            "created_at) VALUES (?, ?, ?, ?, ?)",
            [
                ("u_argon", "req-1", "log_workout",
                 '{"workout": {"id": "w-active"}, "ok": true}', 60000),
                ("u_argon", "req-pending", "log_workout", "__pending__", 60001),
            ],
        )
        connection.executemany(
            "INSERT INTO pending_actions (id, user_id, action, payload_json, "
            "expires_at, consumed_at) VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("pa-1", "u_argon", "delete_workout",
                 '{"workoutId":"w-active"}', 4102444800000, None),
                ("pa-consumed", "u_argon", "delete_meal",
                 '{"mealId":"meal-1"}', 1000, 900),
            ],
        )
        connection.executemany(
            "INSERT INTO mcp_audit (id, user_id, client_id, tool, args_json, "
            "result_summary, before_json, after_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("audit-mcp-1", "u_argon", "client_gymlog_spa", "log_workout",
                 '{"date":"2026-04-01"}', "Logged workout", None,
                 '{"kind":"workout","workout":{"workout":{"id":"w-active"}}}',
                 70000),
                ("audit-mcp-2", "u_scrypt", None, "create_food_item", "{}",
                 "Created",
                 '{"kind":"food_item","foodItem":{"id":"food-4"}}',
                 '{"kind":"food_item","foodItem":{"id":"food-4"}}', 70001),
            ],
        )
        connection.executemany(
            "INSERT INTO rate_limits (key, attempts15, window15_start, attempts60, "
            "window60_start, attempts1440, window1440_start, blocked_until, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("login:ip:1.2.3.4", 3, 1000, 5, 900, 8, 800, 0, 1100),
                ("login:email:hash", 10, 2000, 20, 1900, 30, 1800,
                 4102444800000, 2100),
            ],
        )
        connection.commit()
    finally:
        connection.close()
    return path


@pytest.fixture(scope="module")
def legacy_db_path(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("legacy") / "legacy.db"
    return _build_legacy_sqlite(path)


@pytest.fixture
def source_url(legacy_db_path: Path) -> str:
    return f"sqlite:///{legacy_db_path}"


def run_etl(source_url: str, **options):
    stdout = StringIO()
    stderr = StringIO()
    call_command(
        ImportLegacyCommand(),
        source=source_url,
        stdout=stdout,
        stderr=stderr,
        **options,
    )
    return stdout.getvalue(), stderr.getvalue()


def run_etl_error(source_url: str, **options):
    stdout = StringIO()
    stderr = StringIO()
    with pytest.raises(CommandError) as exc_info:
        call_command(
            ImportLegacyCommand(),
            source=source_url,
            stdout=stdout,
            stderr=stderr,
            **options,
        )
    return stdout.getvalue(), stderr.getvalue(), exc_info.value


def _all_target_counts() -> dict[str, int]:
    return {
        "users": User.objects.count(),
        "approvals": Approval.objects.count(),
        "sessions": Session.objects.count(),
        "oauth_clients": OAuthClient.objects.count(),
        "oauth_resources": OAuthResource.objects.count(),
        "oauth_links": OAuthClientResource.objects.count(),
        "oauth_consents": OAuthConsent.objects.count(),
        "oauth_refresh": OAuthRefreshToken.objects.count(),
        "oauth_access": OAuthAccessToken.objects.count(),
        "oauth_codes": OAuthAuthorizationCode.objects.count(),
        "jwks": OAuthJWK.objects.count(),
        "muscle_groups": MuscleGroup.objects.count(),
        "equipment": Equipment.objects.count(),
        "categories": ExerciseCategory.objects.count(),
        "targets": ExerciseTarget.objects.count(),
        "exercises": Exercise.objects.count(),
        "aliases": ExerciseAlias.objects.count(),
        "secondary": ExerciseSecondaryMuscleGroup.objects.count(),
        "workouts": Workout.objects.count(),
        "workout_exercises": WorkoutExercise.objects.count(),
        "sets": WorkoutSet.objects.count(),
        "profiles": UserProfile.objects.count(),
        "food_items": FoodItem.objects.count(),
        "meals": Meal.objects.count(),
        "meal_items": MealItem.objects.count(),
        "admin_audit": AdminAudit.objects.count(),
        "idempotency": IdempotencyKey.objects.count(),
        "pending": PendingAction.objects.count(),
        "mcp_audit": McpAudit.objects.count(),
        "rate_limits": RateLimit.objects.count(),
    }


def test_dry_run_validates_without_writing(source_url: str):
    output, _ = run_etl(source_url, dry_run=True, format="json")
    report = json.loads(output)
    assert report["ok"] is True
    assert report["mode"] == "dry_run"
    assert report["target_empty"] is True
    assert report["tables"]["accounts_user"]["source_count"] == 6
    assert report["tables"]["accounts_user"]["target_count"] == 0
    assert report["tables"]["training_exercises"]["source_count"] == 3
    assert report["tables"]["nutrition_food_items"]["source_count"] == 4
    assert report["tables"]["oauth_client"]["source_count"] == 2
    assert all(count == 0 for count in _all_target_counts().values())
    assert report["skipped_tables"]["session"]["source_count"] == 1


def test_import_preserves_ids_counts_checksums_and_skips_ephemeral_tables(
    source_url: str,
):
    output, _ = run_etl(source_url, format="json")
    report = json.loads(output)
    assert report["ok"] is True
    assert report["mode"] == "import"
    assert report["checksums_match"] is True
    assert all(entry["match"] for entry in report["tables"].values())
    counts = _all_target_counts()
    assert counts["users"] == 6
    assert counts["approvals"] == 6
    assert counts["exercises"] == 3
    assert counts["aliases"] == 3
    assert counts["secondary"] == 2
    assert counts["workouts"] == 3
    assert counts["sets"] == 4
    assert counts["food_items"] == 4
    assert counts["meals"] == 3
    assert counts["meal_items"] == 5
    assert counts["oauth_clients"] == 2
    assert counts["oauth_resources"] == 2
    assert counts["oauth_links"] == 3
    assert counts["oauth_consents"] == 2
    assert counts["sessions"] == 0
    assert counts["oauth_refresh"] == 0
    assert counts["oauth_access"] == 0
    assert counts["oauth_codes"] == 0
    assert counts["jwks"] == 0
    assert not Session.objects.filter(pk="s-old").exists()
    assert not OAuthJWK.objects.filter(pk="old-jwk").exists()
    assert not OAuthAccessToken.objects.filter(pk="at-old").exists()
    assert not OAuthRefreshToken.objects.filter(pk="rt-old").exists()
    assert not OAuthAuthorizationCode.objects.filter(pk="code-old").exists()
    assert report["summary"]["roles"] == {"admin": 1, "user": 5}
    assert report["summary"]["approvals"] == {"approved": 4, "pending": 1, "rejected": 1}
    assert report["summary"]["deleted_counts"] == {
        "workouts": 1,
        "sets": 1,
        "meals": 1,
        "meal_items": 1,
        "food_items_inactive": 1,
        "exercises_inactive": 1,
        "custom_exercises": 2,
    }

    argon = User.objects.get(pk="u_argon")
    assert argon.email == "argon@example.com"
    assert argon.name == "Argon User"
    assert argon.email_verified is True
    assert argon.image == ""
    assert argon.role == "user"
    assert argon.banned is False
    assert argon.ban_reason == ""
    assert argon.created_at.year == 2026
    assert argon.created_at.hour == 7
    assert argon.created_at.minute == 30
    assert argon.updated_at.microsecond == 123456
    assert argon.password.startswith("argon2id_go$$argon2id$v=19$")
    scrypt = User.objects.get(pk="u_scrypt")
    assert scrypt.password.startswith("scrypt_legacy$")
    assert len(scrypt.password) > 128
    banned = User.objects.get(pk="u_banned")
    assert banned.banned is True
    assert banned.ban_reason == "Banned reason"
    assert banned.ban_expires is not None and banned.ban_expires.year == 2027
    pending = Approval.objects.get(pk="u_pending")
    assert pending.status == "pending"
    assert pending.reviewed_by == ""
    assert pending.note == ""

    bench = Exercise.objects.get(pk="ex-bench")
    assert bench.dataset_id == "0025"
    assert bench.instructions_ru == ["Шаг 1", "Шаг 2"]
    assert bench.is_custom is False
    custom = Exercise.objects.get(pk="ex-custom")
    assert custom.owner_id == "u_argon"
    assert custom.is_custom is True
    assert Exercise.objects.get(pk="ex-custom-inactive").is_active is False
    assert ExerciseAlias.objects.get(pk="al-3").user_id == "u_argon"
    assert list(
        ExerciseSecondaryMuscleGroup.objects.filter(exercise_id="ex-bench")
        .order_by("position")
        .values_list("muscle_group_id", flat=True)
    ) == ["mg-back"]

    workout = Workout.objects.get(pk="w-active")
    assert workout.user_id == "u_argon"
    assert workout.deleted_at is None
    assert Workout.objects.get(pk="w-deleted").deleted_at == 13000
    assert WorkoutSet.objects.get(pk="set-del").deleted_at == 10012
    assert WorkoutSet.objects.get(pk="set-1").weight_kg == 80.5
    profile = UserProfile.objects.get(pk="u_argon")
    assert profile.focus_groups == ["chest", "back"]

    food = FoodItem.objects.get(pk="food-1")
    assert food.owner_id == "u_argon"
    assert food.calories == 389.0
    assert food.protein == 16.9
    water = FoodItem.objects.get(pk="food-2")
    assert water.calories is None and water.protein is None
    assert water.fat is None and water.carbs is None
    old_food = FoodItem.objects.get(pk="food-3")
    assert old_food.is_active is False
    assert old_food.protein is None
    meal = Meal.objects.get(pk="meal-1")
    assert meal.owner_id == "u_argon"
    assert meal.source == "web"
    assert Meal.objects.get(pk="meal-del").deleted_at == 43000
    assert MealItem.objects.get(pk="mi-del").deleted_at == 40006
    assert MealItem.objects.get(pk="mi-reused").deleted_at is None
    assert MealItem.objects.get(pk="mi-1").food_id == "food-1"

    client = OAuthClient.objects.get(pk="oc-spa")
    assert client.client_id == "client_gymlog_spa"
    assert client.disabled is False
    assert client.skip_consent is True
    assert client.redirect_uris == [
        "https://app.example/callback",
        "http://localhost:5173/oauth/callback",
    ]
    assert client.metadata == {"z": 2, "a": 1}
    assert client.grant_types == ["authorization_code", "refresh_token"]
    disabled_client = OAuthClient.objects.get(pk="oc-agent")
    assert disabled_client.disabled is True
    assert disabled_client.user_id == "u_admin"
    assert disabled_client.created_at.year == 1970
    resource = OAuthResource.objects.get(pk="res-mcp")
    assert resource.identifier == "https://gymlog.example/mcp"
    assert resource.disabled is False
    assert resource.allowed_scopes == ["gymlog:read", "gymlog:write"]
    assert resource.metadata == {"b": 2, "a": 1}
    assert OAuthResource.objects.get(pk="res-api").disabled is True
    link = OAuthClientResource.objects.get(pk="ocr-1")
    assert link.client_id == "client_gymlog_spa"
    assert link.resource_id == "https://gymlog.example/mcp"
    assert link.metadata == {"linked": True}
    consent = OAuthConsent.objects.get(pk="consent-1")
    assert consent.user_id == "u_argon"
    assert consent.client_id == "client_gymlog_spa"
    assert consent.resources == ["https://gymlog.example/mcp"]
    assert OAuthConsent.objects.get(pk="consent-2").user_id is None

    assert OAuthClient.objects.get(client_id="client_gymlog_spa").disabled is False
    assert oauth_services.get_client("client_gymlog_spa") is not None
    assert oauth_services.has_consent(
        "u_argon",
        "client_gymlog_spa",
        ["gymlog:read"],
        ["https://gymlog.example/mcp"],
    )

    audit = AdminAudit.objects.get(pk="audit-1")
    assert audit.actor_user_id == "u_admin"
    assert audit.detail_json == '{"reason": "spam", "nested": {"b": 2, "a": 1}}'
    assert AdminAudit.objects.get(pk="audit-2").actor_user_id == ""
    idem = IdempotencyKey.objects.get(user_id="u_argon", request_id="req-1")
    assert idem.response_json == '{"workout": {"id": "w-active"}, "ok": true}'
    assert IdempotencyKey.objects.get(
        user_id="u_argon", request_id="req-pending"
    ).response_json == "__pending__"
    pending_action = PendingAction.objects.get(pk="pa-1")
    assert pending_action.payload_json == '{"workoutId":"w-active"}'
    assert PendingAction.objects.get(pk="pa-consumed").consumed_at == 900
    mcp_audit = McpAudit.objects.get(pk="audit-mcp-1")
    assert mcp_audit.args_json == '{"date":"2026-04-01"}'
    assert mcp_audit.after_json == '{"kind":"workout","workout":{"workout":{"id":"w-active"}}}'
    assert RateLimit.objects.get(pk="login:ip:1.2.3.4").attempts15 == 3
    assert RateLimit.objects.get(pk="login:email:hash").blocked_until == 4102444800000


def test_imported_passwords_work_with_check_password_and_sign_in(source_url: str):
    run_etl(source_url, format="json")
    argon = User.objects.get(pk="u_argon")
    assert argon.check_password(ARGON_PASSWORD)
    assert not argon.check_password("wrong-password")
    scrypt = User.objects.get(pk="u_scrypt")
    assert scrypt.password.startswith("scrypt_legacy$")
    assert scrypt.check_password(SCRYPT_PASSWORD)
    assert not scrypt.check_password("wrong-password")

    client = Client()
    for email, password, user_id in (
        ("argon@example.com", ARGON_PASSWORD, "u_argon"),
        ("scrypt@example.com", SCRYPT_PASSWORD, "u_scrypt"),
    ):
        response = client.post(
            "/api/auth/sign-in/email",
            json.dumps({"email": email, "password": password}),
            content_type="application/json",
            HTTP_ORIGIN="http://localhost:8000",
        )
        assert response.status_code == 200, response.content
        assert Session.objects.filter(user_id=user_id).exists()
    # Old cookie token was not imported.
    assert not Session.objects.filter(pk="s-old").exists()
    assert oauth_services.get_client("client_gymlog_spa").disabled is False


def test_imported_oauth_client_and_resource_work_and_new_jwk_is_generated(source_url: str):
    run_etl(source_url, format="json")
    user = User.objects.get(pk="u_argon")
    token = oauth_services.create_access_token(
        user,
        "client_gymlog_spa",
        ["gymlog:read"],
        "https://gymlog.example/mcp",
    )
    identity = oauth_services.verify_access_token(
        token, "https://gymlog.example/mcp", ["gymlog:read"]
    )
    assert identity.user_id == "u_argon"
    assert identity.client_id == "client_gymlog_spa"
    assert OAuthJWK.objects.filter(pk="old-jwk").count() == 0
    assert OAuthJWK.objects.filter(pk="gymlog-rs256").exists()


def test_imported_mcp_idempotency_pending_confirm_and_undo_are_valid(source_url: str):
    run_etl(source_url, format="json")
    replayed = mcp_services.with_idempotency(
        "u_argon",
        "req-1",
        "log_workout",
        lambda: (_ for _ in ()).throw(AssertionError("must not execute")),
    )
    assert replayed["duplicate"] is True
    assert replayed["ok"] is True
    assert replayed["workout"]["id"] == "w-active"
    with pytest.raises(Exception):
        mcp_services.with_idempotency(
            "u_argon",
            "req-1",
            "different_tool",
            lambda: {},
        )
    payload = mcp_services.consume_confirm_token(
        "u_argon", "pa-1", "delete_workout"
    )
    assert payload == {"workoutId": "w-active"}
    with pytest.raises(Exception):
        mcp_services.consume_confirm_token("u_argon", "pa-1", "delete_workout")

    result = mcp_services.undo_last_change("u_argon")
    assert result["ok"] is True
    assert result["undone_tool"] == "log_workout"
    assert not Workout.objects.filter(pk="w-active").exists()


def test_sync_returns_imported_training_and_nutrition_data(source_url: str):
    run_etl(source_url, format="json")
    state = sync_services.get_full_sync_state("u_argon")
    workout_ids = {bundle["workout"]["id"] for bundle in state["workouts"]}
    assert {"w-active", "w-deleted"}.issubset(workout_ids)
    active_bundle = next(
        bundle for bundle in state["workouts"] if bundle["workout"]["id"] == "w-active"
    )
    set_ids = {
        item["id"]
        for exercise in active_bundle["exercises"]
        for item in exercise["sets"]
    }
    assert {"set-1", "set-2", "set-3", "set-del"}.issubset(set_ids)
    custom_ids = {row["id"] for row in state["customExercises"]}
    assert "ex-custom" in custom_ids
    food_ids = {row["id"] for row in state["foodItems"]}
    assert {"food-1", "food-2", "food-3"}.issubset(food_ids)
    meal_ids = {bundle["meal"]["id"] for bundle in state["meals"]}
    assert {"meal-1", "meal-del"}.issubset(meal_ids)


def test_verify_only_passes_then_detects_target_divergence(source_url: str):
    run_etl(source_url, format="json")
    output, _ = run_etl(source_url, verify_only=True, format="json")
    report = json.loads(output)
    assert report["ok"] is True
    assert report["mode"] == "verify"
    assert report["checksums_match"] is True
    assert all(entry["match"] for entry in report["tables"].values())

    User.objects.filter(pk="u_argon").update(name="Tampered")
    output, _, exc = run_etl_error(source_url, verify_only=True, format="json")
    assert "Verification failed" in str(exc)
    failed = json.loads(output)
    assert failed["ok"] is False
    assert any(
        error["code"] == "checksum_mismatch" for error in failed["errors"]
    )


def test_corrupted_source_is_rejected_and_nothing_written(
    legacy_db_path: Path, tmp_path: Path, source_url: str
):
    broken = tmp_path / "broken.db"
    shutil.copy2(legacy_db_path, broken)
    connection = sqlite3.connect(broken)
    try:
        connection.execute("UPDATE meals SET meal_type = 'invalid' WHERE id = 'meal-1'")
        connection.commit()
    finally:
        connection.close()

    output, _, exc = run_etl_error(f"sqlite:///{broken}", format="json")
    assert "Source integrity validation failed" in str(exc)
    report = json.loads(output)
    assert report["ok"] is False
    assert any(error["code"] == "invalid_meal_type" for error in report["errors"])
    assert all(count == 0 for count in _all_target_counts().values())

    orphaned = tmp_path / "orphaned.db"
    shutil.copy2(legacy_db_path, orphaned)
    connection = sqlite3.connect(orphaned)
    try:
        connection.execute('DELETE FROM "user" WHERE id = \'u_scrypt\'')
        connection.commit()
    finally:
        connection.close()
    output, _, exc = run_etl_error(f"sqlite:///{orphaned}", format="json")
    report = json.loads(output)
    assert report["ok"] is False
    assert any(error["code"] in ("orphan_owner", "orphan_reference") for error in report["errors"])
    assert all(count == 0 for count in _all_target_counts().values())


def test_historical_audit_actor_and_unreachable_profile_are_preserved(
    legacy_db_path: Path, tmp_path: Path
):
    historical = tmp_path / "historical.db"
    shutil.copy2(legacy_db_path, historical)
    connection = sqlite3.connect(historical)
    try:
        connection.execute(
            "INSERT INTO user_profiles (user_id, timezone, units, experience, mode, "
            "days_per_week, focus_groups, created_at, updated_at) "
            "VALUES ('deleted-user-profile', 'UTC', 'metric', 'beginner', 'maintain', 3, '[]', 1, 2)"
        )
        connection.execute(
            "INSERT INTO admin_audit (id, actor_user_id, action, target_type, "
            "target_id, detail_json, ip_address, created_at) "
            "VALUES ('deleted-actor-audit', 'deleted-user', 'user.delete', "
            "'user', 'deleted-user', NULL, '', 3)"
        )
        connection.commit()
    finally:
        connection.close()

    output, _ = run_etl(f"sqlite:///{historical}", format="json")
    report = json.loads(output)
    assert report["ok"] is True
    warning_codes = {warning["code"] for warning in report["warnings"]}
    assert "orphan_owner_preserved" in warning_codes
    assert "orphan_actor_preserved" in warning_codes
    assert UserProfile.objects.filter(user_id="deleted-user-profile").exists()
    assert AdminAudit.objects.filter(
        id="deleted-actor-audit", actor_user_id="deleted-user"
    ).exists()


def test_non_empty_target_and_repeated_import_are_refused(source_url: str):
    User.objects.create_user(
        email="existing@example.com", password="password12345", name="Existing"
    )
    output, _, exc = run_etl_error(source_url, format="json")
    assert "not empty" in str(exc)
    report = json.loads(output)
    assert any(error["code"] == "target_not_empty" for error in report["errors"])
    assert User.objects.count() == 1
    assert Exercise.objects.count() == 0
    assert OAuthClient.objects.count() == 0

    # Fresh target: import once, then a repeat must refuse without changes.
    User.objects.all().delete()
    run_etl(source_url, format="json")
    before = _all_target_counts()
    output, _, exc = run_etl_error(source_url, format="json")
    assert "not empty" in str(exc)
    after = _all_target_counts()
    assert before == after


def test_database_error_rolls_back_the_whole_import(
    monkeypatch, source_url: str
):
    from django.db.models.query import QuerySet

    original = QuerySet.bulk_create

    def flaky_bulk_create(self, objs, *args, **kwargs):
        if self.model.__name__ == "McpAudit":
            raise RuntimeError("simulated failure")
        return original(self, objs, *args, **kwargs)

    monkeypatch.setattr(QuerySet, "bulk_create", flaky_bulk_create)
    output, _, exc = run_etl_error(source_url, format="json")
    report = json.loads(output)
    assert report["ok"] is False
    assert any(error["code"] == "import_failed" for error in report["errors"])
    assert all(count == 0 for count in _all_target_counts().values())


def test_dry_run_reports_real_target_counts_for_mcp_tables(source_url: str):
    run_etl(source_url, format="json")
    output, _ = run_etl(source_url, dry_run=True, format="json")
    report = json.loads(output)
    assert report["ok"] is True
    assert report["target_empty"] is False
    assert (
        report["tables"]["mcp_idempotency_keys"]["target_count"]
        == IdempotencyKey.objects.count()
    )
    assert (
        report["tables"]["mcp_pending_actions"]["target_count"]
        == PendingAction.objects.count()
    )
    assert report["tables"]["mcp_idempotency_keys"]["target_count"] > 0
    assert report["tables"]["mcp_pending_actions"]["target_count"] > 0


def test_etl_target_count_rejects_injected_identifier():
    from apps.etl.importer import EtlError, _target_count

    with pytest.raises(EtlError) as exc_info:
        _target_count('accounts_user"; DROP TABLE accounts_user; --')
    assert exc_info.value.code == "target_schema_missing"


def test_corrupted_role_and_out_of_range_int_are_rejected_without_secret_leaks(
    legacy_db_path: Path, tmp_path: Path
):
    broken = tmp_path / "broken-values.db"
    shutil.copy2(legacy_db_path, broken)
    connection = sqlite3.connect(broken)
    try:
        connection.execute("UPDATE user SET role = 'root' WHERE id = 'u_argon'")
        connection.execute(
            "UPDATE sets SET reps = '99999999999999999999' WHERE id = 'set-1'"
        )
        connection.commit()
    finally:
        connection.close()

    output, _, exc = run_etl_error(f"sqlite:///{broken}", format="json")
    report = json.loads(output)
    assert report["ok"] is False
    codes = {error["code"] for error in report["errors"]}
    assert "invalid_role" in codes
    assert "out_of_range" in codes
    assert all(count == 0 for count in _all_target_counts().values())
    assert "scrypt_legacy$" not in output
    assert ARGON_PASSWORD not in output
    assert SCRYPT_PASSWORD not in output
