"""Prepare the chart of one run, or of every run departing within 4 hours."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.waitlist.services.chart import prepare_chart, prepare_due_charts


class Command(BaseCommand):
    """``manage.py prepare_chart [--run-id N [--force]]``."""

    help = "Chart one run (--run-id) or every run that departs within 4 hours."

    def add_arguments(self, parser: Any) -> None:
        """Define --run-id and --force."""
        parser.add_argument("--run-id", type=int)
        parser.add_argument("--force", action="store_true", help="ignore the 4-hour window")

    def handle(self, *args: Any, **options: Any) -> None:
        """Run the chart(s) and print a summary."""
        if options["run_id"]:
            r = prepare_chart(options["run_id"], force=options["force"])
            self.stdout.write(
                f"run {r.run_id}: dropped {r.dropped} WL passenger(s), {r.refunds} refund(s)"
                + (" (already charted)" if r.already_charted else "")
            )
        else:
            self.stdout.write(f"charted runs: {prepare_due_charts()}")
