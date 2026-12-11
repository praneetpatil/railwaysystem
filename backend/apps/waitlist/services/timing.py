"""Departure times of a run at a given stop."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from apps.catalog.models import TrainRoute
from apps.inventory.models import TrainRun

IST = ZoneInfo("Asia/Kolkata")


def departure_at(run: TrainRun, stop_seq: int) -> datetime:
    """Departure of ``run`` from stop ``stop_seq`` (arrival time at the last stop)."""
    stop = TrainRoute.objects.get(train_id=run.train_id, stop_seq=stop_seq)
    at: time = stop.departure_time or stop.arrival_time or time(0, 0)
    day = run.journey_date + timedelta(days=stop.day_offset)
    return datetime.combine(day, at, tzinfo=IST)


def hours_until(moment: datetime, now: datetime) -> float:
    """Hours from ``now`` until ``moment`` (negative when ``moment`` has passed)."""
    return (moment - now).total_seconds() / 3600.0
