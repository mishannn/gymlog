"""Create the first approved administrator account (one-time bootstrap)."""

from __future__ import annotations

import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts import services
from apps.accounts.audit import record_admin_audit


class Command(BaseCommand):
    help = "Create the first administrator account when no users exist."

    def add_arguments(self, parser):
        parser.add_argument("--email", default=os.environ.get("ADMIN_EMAIL", ""))
        parser.add_argument("--password", default=os.environ.get("ADMIN_PASSWORD", ""))
        parser.add_argument("--name", default=os.environ.get("ADMIN_NAME", ""))
        parser.add_argument(
            "--force",
            action="store_true",
            help="Allow creating an administrator even when users already exist.",
        )

    def handle(self, *args, **options):
        positional = list(options.get("args") or args or [])
        raw_email = options.get("email") or (positional[0] if len(positional) > 0 else "")
        raw_password = options.get("password") or (positional[1] if len(positional) > 1 else "")
        raw_name = options.get("name") or (positional[2] if len(positional) > 2 else "")
        email = services.normalize_email(raw_email)
        password = raw_password or ""
        name = (raw_name or "").strip()
        if (
            not email
            or "@" not in email
            or len(password) < 8
            or len(password) > 200
            or not name
        ):
            raise CommandError("Provide email, password (8-200) and name.")
        if services.User.objects.exists() and not options.get("force"):
            raise CommandError("Users already exist.")
        try:
            with transaction.atomic():
                user = services.create_user(
                    email, password, name, "admin", approved=True, reviewer_id=None
                )
                record_admin_audit(
                    actor_user_id=None,
                    action="admin.bootstrap",
                    target_type="system",
                    target_id=user.id,
                    detail={"email": email},
                    ip_address=None,
                )
        except services.UserAlreadyExists as exc:
            raise CommandError("A user with this email already exists.") from exc
        self.stdout.write(
            self.style.SUCCESS(f"Created administrator {user.email} ({user.id})")
        )
