from django.conf import settings
from django.core.management.base import BaseCommand

from apps.oauth.services import provision_clients


class Command(BaseCommand):
    help = (
        "Idempotently create the gymlog-spa and gymlog-agent OAuth clients, "
        "resources and client-resource links."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "base",
            nargs="?",
            default=None,
            help="Public base URL (defaults to PUBLIC_BASE_URL / BETTER_AUTH_URL).",
        )
        parser.add_argument(
            "--base-url",
            dest="base_url",
            default=None,
            help="Public base URL (overrides the positional argument).",
        )

    def handle(self, *args, **options):
        base = (
            options.get("base_url")
            or options.get("base")
            or getattr(settings, "PUBLIC_BASE_URL", "")
            or "http://localhost:8000"
        )
        base = base.rstrip("/")
        resources, clients, links = provision_clients(base)
        self.stdout.write(
            f"Provisioned {resources} resources, {clients} clients and {links} links for {base}."
        )
