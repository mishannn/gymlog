"""Legacy Go -> Django schema ETL: snapshot validation, import and verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from django.db import connection, transaction

from apps.accounts.models import AdminAudit, Approval, RateLimit, User
from apps.mcp_api.models import IdempotencyKey, McpAudit, PendingAction
from apps.nutrition.models import FoodItem, Meal, MealItem
from apps.oauth.models import (
    OAuthClient,
    OAuthClientResource,
    OAuthConsent,
    OAuthResource,
)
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

from .normalize import records_checksum
from .source import SourceError, open_source
from .transform import (
    REQUIRED_SOURCE_COLUMNS,
    SKIPPED_SOURCE_TABLES,
    build_source_records,
    summary_from_records,
)

TARGET_DOMAIN_TABLES = (
    "accounts_user",
    "accounts_approval",
    "accounts_admin_audit",
    "accounts_rate_limit",
    "accounts_session",
    "oauth_client",
    "oauth_resource",
    "oauth_client_resource",
    "oauth_consent",
    "oauth_access_token",
    "oauth_refresh_token",
    "oauth_authorization_code",
    "oauth_jwk",
    "training_muscle_groups",
    "training_equipment",
    "training_exercise_categories",
    "training_exercise_targets",
    "training_exercises",
    "training_exercise_aliases",
    "training_exercise_secondary_muscles",
    "training_workouts",
    "training_workout_exercises",
    "training_workout_sets",
    "training_user_profiles",
    "nutrition_food_items",
    "nutrition_meals",
    "nutrition_meal_items",
    "idempotency_keys",
    "pending_actions",
    "mcp_audit",
)

SKIPPED_TARGET_MAP = {
    "session": "accounts_session",
    "verification": None,
    "jwks": "oauth_jwk",
    "oauthRefreshToken": "oauth_refresh_token",
    "oauthAccessToken": "oauth_access_token",
    "oauthClientAssertion": None,
    "oauth_authorization_codes": "oauth_authorization_code",
}

PROJECTION_JSON_TEXT_FIELDS = {
    "accounts_admin_audit": {"detail_json"},
    "mcp_idempotency_keys": {"response_json"},
    "mcp_pending_actions": {"payload_json"},
    "mcp_audit": {"args_json", "before_json", "after_json"},
}


@dataclass(frozen=True)
class TableSpec:
    target_table: str
    source_table: str
    model: type
    sort_keys: tuple[str, ...]
    exclude_fields: tuple[str, ...] = ()

    def fields(self) -> list[str]:
        return [
            field.attname
            for field in self.model._meta.concrete_fields
            if field.attname not in self.exclude_fields
        ]


TABLE_SPECS: tuple[TableSpec, ...] = (
    TableSpec("accounts_user", "user", User, ("id",)),
    TableSpec("accounts_approval", "user_approval", Approval, ("user_id",)),
    TableSpec("training_muscle_groups", "muscle_groups", MuscleGroup, ("id",)),
    TableSpec("training_equipment", "equipment", Equipment, ("id",)),
    TableSpec(
        "training_exercise_categories", "exercise_categories", ExerciseCategory, ("id",)
    ),
    TableSpec("training_exercise_targets", "exercise_targets", ExerciseTarget, ("id",)),
    TableSpec("training_exercises", "exercises", Exercise, ("id",)),
    TableSpec(
        "training_exercise_aliases", "exercise_aliases", ExerciseAlias, ("id",)
    ),
    TableSpec(
        "training_exercise_secondary_muscles",
        "exercise_secondary_muscle_groups",
        ExerciseSecondaryMuscleGroup,
        ("exercise_id", "muscle_group_id"),
        exclude_fields=("id",),
    ),
    TableSpec("training_workouts", "workouts", Workout, ("id",)),
    TableSpec(
        "training_workout_exercises", "workout_exercises", WorkoutExercise, ("id",)
    ),
    TableSpec("training_workout_sets", "sets", WorkoutSet, ("id",)),
    TableSpec("training_user_profiles", "user_profiles", UserProfile, ("user_id",)),
    TableSpec("nutrition_food_items", "food_items", FoodItem, ("id",)),
    TableSpec("nutrition_meals", "meals", Meal, ("id",)),
    TableSpec("nutrition_meal_items", "meal_items", MealItem, ("id",)),
    TableSpec("oauth_client", "oauthClient", OAuthClient, ("id",)),
    TableSpec("oauth_resource", "oauthResource", OAuthResource, ("id",)),
    TableSpec(
        "oauth_client_resource",
        "oauthClientResource",
        OAuthClientResource,
        ("id",),
    ),
    TableSpec("oauth_consent", "oauthConsent", OAuthConsent, ("id",)),
    TableSpec("accounts_admin_audit", "admin_audit", AdminAudit, ("id",)),
    TableSpec(
        "mcp_idempotency_keys",
        "idempotency_keys",
        IdempotencyKey,
        ("user_id", "request_id"),
        exclude_fields=("id",),
    ),
    TableSpec("mcp_pending_actions", "pending_actions", PendingAction, ("id",)),
    TableSpec("mcp_audit", "mcp_audit", McpAudit, ("id",)),
    TableSpec("accounts_rate_limit", "rate_limits", RateLimit, ("key",)),
)

TABLE_SPEC_BY_NAME = {spec.target_table: spec for spec in TABLE_SPECS}


class EtlError(Exception):
    def __init__(self, code: str, message: str, report: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.report = report


_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _target_count(table: str) -> int:
    if not _IDENTIFIER_RE.match(table):
        raise EtlError(
            "target_schema_missing",
            "Target database schema could not be inspected.",
        )
    try:
        with connection.cursor() as cursor:
            if table not in connection.introspection.table_names(cursor):
                return 0
            quoted = connection.ops.quote_name(table)
            cursor.execute(f"SELECT COUNT(*) FROM {quoted}")
            row = cursor.fetchone()
            return int(row[0]) if row else 0
    except Exception:
        raise EtlError(
            "target_schema_missing",
            "Target database schema could not be inspected.",
        ) from None


def _target_counts() -> dict[str, int]:
    counts = {table: _target_count(table) for table in TARGET_DOMAIN_TABLES}
    # Report keys use the legacy/target record names; map aliases such as
    # mcp_idempotency_keys -> idempotency_keys to the real Django table counts.
    for spec in TABLE_SPECS:
        if spec.target_table not in counts:
            counts[spec.target_table] = counts.get(spec.model._meta.db_table, 0)
    return counts


def _load_source_snapshot(source_url: str):
    try:
        with open_source(source_url) as source:
            dialect = source.dialect
            schema_issues: list[dict[str, str]] = []
            raw_tables: dict[str, list[dict[str, Any]]] = {}
            available_tables: set[str] = set()
            for table, columns in REQUIRED_SOURCE_COLUMNS.items():
                if not source.has_table(table):
                    schema_issues.append(
                        {
                            "table": table,
                            "code": "missing_table",
                            "message": "required source table is missing",
                        }
                    )
                    raw_tables[table] = []
                    continue
                available_tables.add(table)
                existing = source.columns(table)
                missing = [column for column in columns if column not in existing]
                if missing:
                    schema_issues.append(
                        {
                            "table": table,
                            "code": "missing_column",
                            "message": "required source column is missing: "
                            + ", ".join(missing),
                        }
                    )
                    raw_tables[table] = []
                    continue
                raw_tables[table] = source.fetch_all(table)
            skipped_source_counts = {
                table: source.count_if_exists(table)
                for table in SKIPPED_SOURCE_TABLES
            }
    except SourceError as exc:
        raise EtlError("source_unavailable", str(exc)) from None
    return raw_tables, skipped_source_counts, schema_issues, dialect


def _source_table_projection(
    spec: TableSpec, records: list[dict[str, Any]]
) -> dict[str, Any]:
    fields = spec.fields()
    checksum = records_checksum(
        records,
        fields,
        spec.sort_keys,
        PROJECTION_JSON_TEXT_FIELDS.get(spec.target_table),
    )
    return {
        "source_table": spec.source_table,
        "source_count": len(records),
        "source_checksum": checksum,
        "fields": fields,
    }


def _target_projection(spec: TableSpec) -> tuple[int, str]:
    fields = spec.fields()
    records: list[dict[str, Any]] = []
    for obj in spec.model._default_manager.all().iterator(chunk_size=1000):
        records.append({field: getattr(obj, field) for field in fields})
    checksum = records_checksum(
        records,
        fields,
        spec.sort_keys,
        PROJECTION_JSON_TEXT_FIELDS.get(spec.target_table),
    )
    return len(records), checksum


def _skipped_report(
    source_counts: dict[str, int], target_counts: dict[str, int]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for table in SKIPPED_SOURCE_TABLES:
        target_table = SKIPPED_TARGET_MAP.get(table)
        out[table] = {
            "source_count": source_counts.get(table, 0),
            "target_table": target_table,
            "target_count": target_counts.get(target_table, 0)
            if target_table
            else 0,
        }
    return out


def _table_report(
    *,
    source_plan: dict[str, dict[str, Any]],
    target_counts: dict[str, int] | None = None,
    target_plan: dict[str, tuple[int, str]] | None = None,
) -> dict[str, Any]:
    tables: dict[str, Any] = {}
    for spec in TABLE_SPECS:
        source_info = source_plan[spec.target_table]
        target_count = None
        target_checksum = None
        if target_counts is not None:
            target_count = target_counts.get(spec.target_table, 0)
        if target_plan is not None:
            count, checksum = target_plan[spec.target_table]
            target_count = count
            target_checksum = checksum
        match = None
        if target_plan is not None:
            match = (
                target_count == source_info["source_count"]
                and target_checksum == source_info["source_checksum"]
            )
        tables[spec.target_table] = {
            "source_table": spec.source_table,
            "source_count": source_info["source_count"],
            "source_checksum": source_info["source_checksum"],
            "target_table": spec.target_table,
            "target_count": target_count,
            "target_checksum": target_checksum,
            "match": match,
        }
    return tables


def _base_report(
    *,
    mode: str,
    dialect: str,
    ok: bool,
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]],
    tables: dict[str, Any],
    skipped_tables: dict[str, Any],
    summary: dict[str, Any],
    integrity: dict[str, Any],
    target_empty: bool | None = None,
    checksums_match: bool | None = None,
) -> dict[str, Any]:
    report = {
        "command": "import_legacy",
        "mode": mode,
        "ok": ok,
        "source": {"dialect": dialect},
        "target": {"dialect": connection.vendor},
        "errors": errors,
        "warnings": warnings,
        "tables": tables,
        "skipped_tables": skipped_tables,
        "summary": summary,
        "integrity": integrity,
    }
    if target_empty is not None:
        report["target_empty"] = target_empty
    if checksums_match is not None:
        report["checksums_match"] = checksums_match
    return report


def _source_plan(records: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    return {
        spec.target_table: _source_table_projection(spec, records[spec.target_table])
        for spec in TABLE_SPECS
    }


def _validate_and_transform(raw_tables, schema_issues, dialect):
    if schema_issues:
        return None, None, schema_issues, dialect
    records, ctx = build_source_records(raw_tables)
    return records, ctx, schema_issues, dialect


def _error_report(
    *,
    mode: str,
    dialect: str,
    errors: list[dict[str, str]],
    warnings: list[dict[str, str]] | None = None,
    summary: dict[str, Any] | None = None,
    skipped_tables: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _base_report(
        mode=mode,
        dialect=dialect,
        ok=False,
        errors=errors,
        warnings=warnings or [],
        tables={},
        skipped_tables=skipped_tables or {},
        summary=summary or {},
        integrity={
            "before": {"ok": False, "issues": errors, "warnings": warnings or []},
            "after": {"ok": False, "issues": []},
        },
    )


def run_dry_run(source_url: str) -> dict[str, Any]:
    raw_tables, skipped_source, schema_issues, dialect = _load_source_snapshot(source_url)
    if schema_issues:
        raise EtlError(
            "source_invalid",
            "Source schema validation failed.",
            _error_report(mode="dry_run", dialect=dialect, errors=schema_issues),
        )
    records, ctx, _, _ = _validate_and_transform(
        raw_tables, schema_issues, dialect
    )
    del raw_tables
    if ctx.issues:
        raise EtlError(
            "source_invalid",
            f"Source integrity validation failed with {len(ctx.issues)} issue(s).",
            _error_report(
                mode="dry_run",
                dialect=dialect,
                errors=ctx.issues,
                warnings=ctx.warnings,
                skipped_tables=_skipped_report(skipped_source, {}),
            ),
        )
    source_plan = _source_plan(records)
    target_counts = _target_counts()
    non_empty = {table: count for table, count in target_counts.items() if count > 0}
    warnings = list(ctx.warnings)
    if non_empty:
        warnings.append(
            {
                "table": "target",
                "code": "target_not_empty",
                "message": "target contains existing domain rows; a normal import would be refused",
            }
        )
    skipped_target = {
        table: target_counts.get(table, 0)
        for table in SKIPPED_TARGET_MAP.values()
        if table
    }
    report = _base_report(
        mode="dry_run",
        dialect=dialect,
        ok=True,
        errors=[],
        warnings=warnings,
        tables=_table_report(
            source_plan=source_plan, target_counts=target_counts
        ),
        skipped_tables=_skipped_report(skipped_source, skipped_target),
        summary=summary_from_records(records),
        integrity={
            "before": {"ok": True, "issues": [], "warnings": ctx.warnings},
            "after": {"ok": None, "issues": []},
        },
        target_empty=not non_empty,
    )
    return report


def run_verify(source_url: str) -> dict[str, Any]:
    raw_tables, skipped_source, schema_issues, dialect = _load_source_snapshot(source_url)
    if schema_issues:
        raise EtlError(
            "source_invalid",
            "Source schema validation failed.",
            _error_report(mode="verify", dialect=dialect, errors=schema_issues),
        )
    records, ctx, _, _ = _validate_and_transform(
        raw_tables, schema_issues, dialect
    )
    del raw_tables
    if ctx.issues:
        raise EtlError(
            "source_invalid",
            f"Source integrity validation failed with {len(ctx.issues)} issue(s).",
            _error_report(
                mode="verify",
                dialect=dialect,
                errors=ctx.issues,
                warnings=ctx.warnings,
                skipped_tables=_skipped_report(skipped_source, {}),
            ),
        )
    source_plan = _source_plan(records)
    target_counts = _target_counts()
    target_plan: dict[str, tuple[int, str]] = {}
    mismatches: list[dict[str, str]] = []
    for spec in TABLE_SPECS:
        count, checksum = _target_projection(spec)
        target_plan[spec.target_table] = (count, checksum)
        source_info = source_plan[spec.target_table]
        if count != source_info["source_count"]:
            mismatches.append(
                {
                    "table": spec.source_table,
                    "code": "count_mismatch",
                    "message": f"source={source_info['source_count']} target={count}",
                }
            )
        elif checksum != source_info["source_checksum"]:
            mismatches.append(
                {
                    "table": spec.source_table,
                    "code": "checksum_mismatch",
                    "message": "stable projection checksum differs",
                }
            )
    skipped_target = {
        table: target_counts.get(table, 0)
        for table in SKIPPED_TARGET_MAP.values()
        if table
    }
    ok = not mismatches
    report = _base_report(
        mode="verify",
        dialect=dialect,
        ok=ok,
        errors=mismatches,
        warnings=ctx.warnings,
        tables=_table_report(
            source_plan=source_plan, target_counts=target_counts, target_plan=target_plan
        ),
        skipped_tables=_skipped_report(skipped_source, skipped_target),
        summary=summary_from_records(records),
        integrity={
            "before": {"ok": True, "issues": [], "warnings": ctx.warnings},
            "after": {"ok": ok, "issues": mismatches, "warnings": []},
        },
        checksums_match=ok,
    )
    if not ok:
        raise EtlError(
            "verification_failed",
            f"Verification failed: {len(mismatches)} table mismatch(es).",
            report,
        )
    return report


def _insert_records(records: dict[str, list[dict[str, Any]]], batch_size: int) -> None:
    for spec in TABLE_SPECS:
        rows = records[spec.target_table]
        if not rows:
            continue
        objects = [spec.model(**row) for row in rows]
        spec.model._default_manager.bulk_create(objects, batch_size=batch_size)
        if spec.model is User:
            # User.created_at / updated_at use auto_now(_add), so bulk_create
            # overwrites explicitly supplied values; restore the exact legacy
            # timestamps before leaving the transaction.
            with connection.cursor() as cursor:
                cursor.executemany(
                    "UPDATE accounts_user SET created_at = %s, updated_at = %s WHERE id = %s",
                    [
                        (row["created_at"], row["updated_at"], row["id"])
                        for row in rows
                    ],
                )


def run_import(source_url: str, *, batch_size: int = 500) -> dict[str, Any]:
    raw_tables, skipped_source, schema_issues, dialect = _load_source_snapshot(source_url)
    if schema_issues:
        raise EtlError(
            "source_invalid",
            "Source schema validation failed.",
            _error_report(mode="import", dialect=dialect, errors=schema_issues),
        )
    records, ctx, _, _ = _validate_and_transform(
        raw_tables, schema_issues, dialect
    )
    del raw_tables
    if ctx.issues:
        raise EtlError(
            "source_invalid",
            f"Source integrity validation failed with {len(ctx.issues)} issue(s).",
            _error_report(
                mode="import",
                dialect=dialect,
                errors=ctx.issues,
                warnings=ctx.warnings,
                skipped_tables=_skipped_report(skipped_source, {}),
            ),
        )
    source_plan = _source_plan(records)
    target_counts_before = _target_counts()
    non_empty = {
        table: count for table, count in target_counts_before.items() if count > 0
    }
    if non_empty:
        error = {
            "table": "target",
            "code": "target_not_empty",
            "message": "target database contains existing domain rows; import refused",
        }
        report = _base_report(
            mode="import",
            dialect=dialect,
            ok=False,
            errors=[error],
            warnings=ctx.warnings,
            tables=_table_report(
                source_plan=source_plan, target_counts=target_counts_before
            ),
            skipped_tables=_skipped_report(skipped_source, target_counts_before),
            summary=summary_from_records(records),
            integrity={
                "before": {"ok": True, "issues": [], "warnings": ctx.warnings},
                "after": {"ok": False, "issues": [error]},
            },
            target_empty=False,
        )
        raise EtlError(
            "target_not_empty",
            "Target database is not empty; import refused.",
            report,
        )

    try:
        with transaction.atomic():
            _insert_records(records, batch_size)
            target_plan: dict[str, tuple[int, str]] = {}
            mismatches: list[dict[str, str]] = []
            for spec in TABLE_SPECS:
                count, checksum = _target_projection(spec)
                target_plan[spec.target_table] = (count, checksum)
                source_info = source_plan[spec.target_table]
                if count != source_info["source_count"]:
                    mismatches.append(
                        {
                            "table": spec.source_table,
                            "code": "count_mismatch",
                            "message": f"source={source_info['source_count']} target={count}",
                        }
                    )
                elif checksum != source_info["source_checksum"]:
                    mismatches.append(
                        {
                            "table": spec.source_table,
                            "code": "checksum_mismatch",
                            "message": "stable projection checksum differs",
                        }
                    )
            if mismatches:
                report = _base_report(
                    mode="import",
                    dialect=dialect,
                    ok=False,
                    errors=mismatches,
                    warnings=ctx.warnings,
                    tables=_table_report(
                        source_plan=source_plan,
                        target_counts=target_counts_before,
                        target_plan=target_plan,
                    ),
                    skipped_tables=_skipped_report(skipped_source, target_counts_before),
                    summary=summary_from_records(records),
                    integrity={
                        "before": {"ok": True, "issues": [], "warnings": ctx.warnings},
                        "after": {"ok": False, "issues": mismatches},
                    },
                    target_empty=True,
                    checksums_match=False,
                )
                raise EtlError(
                    "verification_failed",
                    "Post-import verification failed; transaction rolled back.",
                    report,
                )
            skipped_target_after = _target_counts()
            ok = True
            report = _base_report(
                mode="import",
                dialect=dialect,
                ok=ok,
                errors=[],
                warnings=ctx.warnings,
                tables=_table_report(
                    source_plan=source_plan,
                    target_counts=target_counts_before,
                    target_plan=target_plan,
                ),
                skipped_tables=_skipped_report(
                    skipped_source, skipped_target_after
                ),
                summary=summary_from_records(records),
                integrity={
                    "before": {"ok": True, "issues": [], "warnings": ctx.warnings},
                    "after": {"ok": True, "issues": [], "warnings": []},
                },
                target_empty=True,
                checksums_match=True,
            )
    except EtlError:
        raise
    except Exception:
        error = {
            "table": "target",
            "code": "import_failed",
            "message": "database write failed; transaction rolled back",
        }
        report = _base_report(
            mode="import",
            dialect=dialect,
            ok=False,
            errors=[error],
            warnings=ctx.warnings,
            tables=_table_report(
                source_plan=source_plan, target_counts=target_counts_before
            ),
            skipped_tables=_skipped_report(skipped_source, target_counts_before),
            summary=summary_from_records(records),
            integrity={
                "before": {"ok": True, "issues": [], "warnings": ctx.warnings},
                "after": {"ok": False, "issues": [error]},
            },
            target_empty=True,
        )
        raise EtlError(
            "import_failed",
            "Database write failed; transaction rolled back.",
            report,
        ) from None
    return report


def format_human_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"ETL mode: {report.get('mode')}")
    lines.append(
        f"Result: {'OK' if report.get('ok') else 'FAILED'} | "
        f"source={report.get('source', {}).get('dialect')} "
        f"target={report.get('target', {}).get('dialect')}"
    )
    if "target_empty" in report:
        lines.append(f"Target empty before import: {report['target_empty']}")
    if "checksums_match" in report:
        lines.append(f"Checksums match: {report['checksums_match']}")
    tables = report.get("tables") or {}
    if tables:
        lines.append("Tables:")
        for table_name in sorted(tables):
            info = tables[table_name]
            parts = [
                f"source={info.get('source_count')}",
                f"target={info.get('target_count')}",
                f"checksum={info.get('source_checksum')}",
            ]
            if info.get("match") is not None:
                parts.append(f"match={'yes' if info.get('match') else 'no'}")
            lines.append(f"  {table_name}: " + " ".join(parts))
    summary = report.get("summary") or {}
    if summary:
        lines.append(f"Roles: {summary.get('roles', {})}")
        lines.append(f"Approvals: {summary.get('approvals', {})}")
        lines.append(f"Banned users: {summary.get('banned_users', 0)}")
        lines.append(f"Deleted/tombstone counts: {summary.get('deleted_counts', {})}")
        lines.append(f"OAuth counts: {summary.get('oauth', {})}")
    skipped = report.get("skipped_tables") or {}
    if skipped:
        rendered = ", ".join(
            f"{name}: source={info.get('source_count')} target={info.get('target_count')}"
            for name, info in sorted(skipped.items())
        )
        lines.append(f"Skipped legacy tables (not migrated): {rendered}")
    warnings = report.get("warnings") or []
    if warnings:
        lines.append("Warnings:")
        for warning in warnings:
            lines.append(
                f"  [{warning.get('table')}] {warning.get('code')}: {warning.get('message')}"
            )
    errors = report.get("errors") or []
    if errors:
        lines.append("Errors:")
        for error in errors:
            lines.append(
                f"  [{error.get('table')}] {error.get('code')}: {error.get('message')}"
            )
    return "\n".join(lines)
