"""Monitoring services used by the periodic jobs (Module 13 extends the invariant checker).

* ``run_all_checks`` reads ``v_invariant_check`` and records open ``invariant_violations``
  (one open row per code + run + details; nothing is inserted twice).
* ``snapshot_metrics`` writes one ``metrics_snapshots`` row from the last few seconds of
  ``transaction_log`` / ``lock_events`` plus live gauges.
* ``cleanup_old_lock_events`` deletes ``lock_events`` older than the retention period.
"""

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db import connection
from django.db.models import Count
from django.utils import timezone

from apps.booking.models import BookingRequest, SeatHold
from apps.monitoring import invariants, metrics
from apps.monitoring.models import MetricsSnapshot

logger = logging.getLogger(__name__)
LOCK_EVENT_RETENTION_DAYS = 14
DELETE_BATCH = 10_000


run_all_checks = invariants.run_all_checks


def update_gauges(now: datetime, active_holds: int) -> None:
    """Refresh the Prometheus gauges that need the database (called every 15 seconds)."""
    from apps.catalog.models import TravelClass
    from apps.concurrency.config import get_active_config
    from apps.waitlist.models import WaitlistQueue

    metrics.ACTIVE_HOLDS.set(active_holds)
    metrics.EXPIRED_ACTIVE_HOLDS.set(
        SeatHold.objects.filter(status="ACTIVE", expires_at__lte=now).count()
    )
    backlog = {c: 0 for c in TravelClass.objects.values_list("class_code", flat=True)}
    for row in (
        WaitlistQueue.objects.filter(queue_type="WL").values("class_code").annotate(n=Count("pk"))
    ):
        backlog[row["class_code"]] = row["n"]
    for class_code, n in backlog.items():
        metrics.WL_BACKLOG.labels(class_code).set(n)
    cfg = get_active_config()
    metrics.set_active_strategy(cfg.strategy, cfg.isolation)


def snapshot_metrics(window_seconds: int = 15, now: datetime | None = None) -> MetricsSnapshot:
    """Insert a ``metrics_snapshots`` row for the last ``window_seconds`` seconds."""
    now = now or timezone.now()
    since = now - timedelta(seconds=window_seconds)
    lat_since = now - timedelta(seconds=60)
    with connection.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FILTER (WHERE status = 'COMMITTED'), "
            "       COUNT(*) FILTER (WHERE status = 'ABORTED') "
            "FROM transaction_log WHERE ended_at >= %s AND ended_at <= %s",
            [since, now],
        )
        commits, aborts = cur.fetchone() or (0, 0)
        cur.execute(
            "SELECT percentile_cont(ARRAY[0.5, 0.95, 0.99]) WITHIN GROUP (ORDER BY latency_ms) "
            "FROM transaction_log WHERE status = 'COMMITTED' AND ended_at >= %s",
            [lat_since],
        )
        pct = (cur.fetchone() or [None])[0] or [None, None, None]
        cur.execute(
            "SELECT AVG(wait_ms) FROM lock_events WHERE event_type = 'GRANTED' AND event_at >= %s",
            [since],
        )
        lock_wait = (cur.fetchone() or [None])[0]
        cur.execute("SELECT COUNT(*) FROM deadlock_events WHERE detected_at >= %s", [since])
        deadlocks = (cur.fetchone() or [0])[0]
        cur.execute(
            "SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database() "
            "AND state = 'active'"
        )
        threads = (cur.fetchone() or [0])[0]

    def dec(value: Any) -> Decimal | None:
        return None if value is None else Decimal(str(round(float(value), 2)))

    active_holds = SeatHold.objects.filter(status="ACTIVE", expires_at__gt=now).count()
    update_gauges(now, active_holds)
    return MetricsSnapshot.objects.create(
        captured_at=now,
        throughput_tps=Decimal(str(round(commits / window_seconds, 2))),
        latency_p50_ms=dec(pct[0]),
        latency_p95_ms=dec(pct[1]),
        latency_p99_ms=dec(pct[2]),
        avg_lock_wait_ms=dec(lock_wait),
        active_holds=active_holds,
        queue_depth=BookingRequest.objects.filter(status="QUEUED").count(),
        commits=commits,
        aborts=aborts,
        deadlocks=deadlocks,
        active_threads=min(int(threads), 32000),
    )


def cleanup_old_lock_events(days: int = LOCK_EVENT_RETENTION_DAYS) -> int:
    """Delete ``lock_events`` older than ``days`` days (in batches); return how many."""
    cutoff = timezone.now() - timedelta(days=days)
    total: int = 0
    while True:
        with connection.cursor() as cur:
            cur.execute(
                "DELETE FROM lock_events WHERE lock_event_id IN ("
                "  SELECT lock_event_id FROM lock_events WHERE event_at < %s LIMIT %s)",
                [cutoff, DELETE_BATCH],
            )
            deleted: int = cur.rowcount
        total += deleted
        if deleted < DELETE_BATCH:
            return total
