"""Open every SCHEDULED run whose booking window has started (Celery calls this in Module 11)."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.inventory.services import open_due_runs


class Command(BaseCommand):
    """``manage.py open_runs --days-ahead 60``."""

    help = "Open SCHEDULED runs whose booking_opens_at has passed and that depart soon enough."

    def add_arguments(self, parser: Any) -> None:
        """Define --days-ahead."""
        parser.add_argument("--days-ahead", type=int, default=60)

    def handle(self, *args: Any, **options: Any) -> None:
        """Open the due runs and print their ids."""
        opened = open_due_runs(days_ahead=options["days_ahead"])
        self.stdout.write(f"Opened {len(opened)} run(s): {opened}")
