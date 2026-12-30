"""Seed exercise vocabularies and the 1324-exercise catalog (idempotent)."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.training.seed import seed_catalog


class Command(BaseCommand):
    help = "Seed exercise vocabularies and the embedded exercise catalog (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dataset",
            dest="dataset",
            default="",
            help="Optional path to an exercises JSON file instead of the embedded asset.",
        )
        parser.add_argument(
            "--allow-small",
            action="store_true",
            help="Allow datasets with fewer than 1000 exercises (tests/fixtures).",
        )

    def handle(self, *args, **options):
        stats = seed_catalog(options["dataset"] or None)
        if stats["exercises"] < 1000 and not options["allow_small"]:
            raise CommandError(f"unexpected catalog: {stats['exercises']} exercises")
        self.stdout.write(
            "Seeded {exercises} exercises, {aliases} aliases, "
            "{secondary} secondary groups in {chunks} batches.".format(**stats)
        )
