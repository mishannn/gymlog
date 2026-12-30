"""Django management command: import / verify the legacy Go Gymlog database."""

from __future__ import annotations

import json
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.etl.importer import (
    EtlError,
    format_human_report,
    run_dry_run,
    run_import,
    run_verify,
)


class Command(BaseCommand):
    help = (
        "Import users, domain data, OAuth clients and MCP state from the legacy "
        "Go database (SQLite or PostgreSQL) into the current Django database."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            default="",
            help="Legacy database URL (defaults to SOURCE_DATABASE_URL).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Validate the source and print the migration plan without writing.",
        )
        parser.add_argument(
            "--verify-only",
            action="store_true",
            help="Compare the source and current target; exit non-zero on mismatch.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="json_output",
            help="Print the machine-readable JSON report only.",
        )
        parser.add_argument(
            "--format",
            choices=("text", "json", "both"),
            default=None,
            help="Report format on stdout (default: text, or json with --json).",
        )
        parser.add_argument(
            "--report",
            "--report-json",
            dest="report_path",
            default="",
            help="Also write the machine-readable JSON report to this path.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=500,
            help="Bulk insert batch size (default: 500).",
        )

    def _emit(self, report: dict, options: dict) -> None:
        report_path = (options.get("report_path") or "").strip()
        serialized = json.dumps(
            report, ensure_ascii=False, indent=2, sort_keys=True
        )
        if report_path:
            Path(report_path).write_text(serialized + "\n", encoding="utf-8")
        fmt = options.get("format")
        if fmt is None:
            fmt = "json" if options.get("json_output") else "text"
        if fmt == "json":
            self.stdout.write(serialized)
        elif fmt == "both":
            self.stdout.write(format_human_report(report))
            self.stdout.write(serialized)
        else:
            self.stdout.write(format_human_report(report))

    def handle(self, *args, **options):
        source = (options.get("source") or "").strip()
        if not source:
            source = (os.environ.get("SOURCE_DATABASE_URL") or "").strip()
        if not source:
            raise CommandError(
                "Provide --source or set SOURCE_DATABASE_URL."
            )
        dry_run = bool(options.get("dry_run"))
        verify_only = bool(options.get("verify_only"))
        if dry_run and verify_only:
            raise CommandError("--dry-run and --verify-only are mutually exclusive.")
        batch_size = int(options.get("batch_size") or 500)
        if batch_size <= 0:
            raise CommandError("--batch-size must be positive.")

        try:
            if verify_only:
                report = run_verify(source)
            elif dry_run:
                report = run_dry_run(source)
            else:
                report = run_import(source, batch_size=batch_size)
        except EtlError as exc:
            report = exc.report
            if report is None:
                from django.db import connection

                mode = (
                    "verify"
                    if verify_only
                    else "dry_run"
                    if dry_run
                    else "import"
                )
                report = {
                    "command": "import_legacy",
                    "mode": mode,
                    "ok": False,
                    "source": {"dialect": "unknown"},
                    "target": {"dialect": connection.vendor},
                    "errors": [
                        {
                            "table": "source",
                            "code": exc.code,
                            "message": exc.message,
                        }
                    ],
                    "warnings": [],
                    "tables": {},
                    "skipped_tables": {},
                    "summary": {},
                    "integrity": {
                        "before": {"ok": False},
                        "after": {"ok": False},
                    },
                }
            self.report = report
            self._emit(report, options)
            raise CommandError(exc.message) from None
        self.report = report
        self._emit(report, options)
