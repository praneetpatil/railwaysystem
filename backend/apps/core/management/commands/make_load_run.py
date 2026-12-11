"""``manage.py make_load_run --train 16589 --date 2026-12-20``: a fresh OPEN run for a load test.

Every strategy of ``load/compare_strategies.py`` books on its own new run, so one strategy
using up the seats never changes the next strategy's starting point. Prints ``{"run_id": N}``.
"""

import json
from datetime import date, timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.inventory.models import TrainRun
from apps.inventory.services import create_run, open_run


class Command(BaseCommand):
    """Create (or reuse) and open a run."""

    help = "Create an OPEN run of a train for a load test and print its id as JSON."

    def add_arguments(self, parser: CommandParser) -> None:
        """``--train`` and ``--date`` (default: today + 5 days)."""
        parser.add_argument("--train", default="16589")
        parser.add_argument("--date", default=None, help="yyyy-mm-dd")

    def handle(self, *args: Any, **opts: Any) -> None:
        """Create the run unless one exists for that date, then open it."""
        try:
            day = (
                date.fromisoformat(opts["date"])
                if opts["date"]
                else timezone.localdate() + timedelta(days=5)
            )
        except ValueError as exc:
            raise CommandError("--date must be yyyy-mm-dd") from exc
        run = TrainRun.objects.filter(train_id=opts["train"], journey_date=day).first()
        if run is None:
            run = create_run(opts["train"], day)
        run = open_run(run.run_id)
        self.stdout.write(json.dumps({"run_id": run.run_id, "date": day.isoformat()}))
