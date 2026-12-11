"""Alerts: creation with de-duplication, and the rule evaluator run every minute.

Rules (the same ones are in ``infra/prometheus/alerts.yml`` for Prometheus):

* LATENCY       hold p95 latency above ``ALERT_LATENCY_P95_MS`` (500 ms) in each of 5 minutes
* DEADLOCK      more than ``ALERT_DEADLOCKS_PER_MINUTE`` (5) deadlocks in a minute
* HOLD_STUCK    ACTIVE holds expired more than ``INVARIANT_HOLD_GRACE_SECONDS`` ago
* QUEUE_BACKLOG waitlist grew by more than ``WL_BACKLOG_GROWTH`` (20) passengers in 10 minutes
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.monitoring.models import Alert

logger = logging.getLogger(__name__)


def raise_alert(
    severity: str, source: str, message: str, ref_id: str | None = None
) -> Alert | None:
    """Create an alert unless an identical unacknowledged one exists (returns ``None`` then)."""
    message = message[:255]
    if Alert.objects.filter(
        source=source, message=message, ref_id=ref_id, acknowledged_at__isnull=True
    ).exists():
        return None
    alert = Alert.objects.create(severity=severity, source=source, message=message, ref_id=ref_id)
    logger.warning("alert", extra={"severity": severity, "source": source, "text": message})
    return alert


def hold_grace_seconds() -> int:
    """How long an expired ACTIVE hold may linger before it counts as stuck."""
    return int(getattr(settings, "INVARIANT_HOLD_GRACE_SECONDS", 45))


def _scalar(sql: str, params: list[Any]) -> Any:
    with connection.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
    return row[0] if row else None


def _latency_alert(now: datetime) -> Alert | None:
    """Hold p95 latency above the threshold in each of the last five one-minute slices."""
    threshold = float(getattr(settings, "ALERT_LATENCY_P95_MS", 500))
    with connection.cursor() as cur:
        cur.execute(
            "SELECT floor(extract(epoch FROM (%s - ended_at)) / 60)::int AS slice, "
            "       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) "
            "FROM transaction_log "
            "WHERE txn_type = 'HOLD' AND status = 'COMMITTED' "
            "  AND ended_at > %s AND ended_at <= %s "
            "GROUP BY 1",
            [now, now - timedelta(minutes=5), now],
        )
        p95 = {int(s): float(v) for s, v in cur.fetchall()}
    if len(p95) == 5 and all(v > threshold for v in p95.values()):
        worst = max(p95.values())
        return raise_alert(
            "WARNING", "LATENCY",
            f"Hold p95 latency above {threshold:.0f} ms for 5 minutes (worst {worst:.0f} ms)",
            "hold_p95",
        )  # fmt: skip
    return None


def _deadlock_alert(now: datetime) -> Alert | None:
    limit = int(getattr(settings, "ALERT_DEADLOCKS_PER_MINUTE", 5))
    count = int(
        _scalar(
            "SELECT COUNT(*) FROM deadlock_events WHERE detected_at > %s AND detected_at <= %s",
            [now - timedelta(minutes=1), now],
        )
        or 0
    )
    if count > limit:
        return raise_alert(
            "WARNING", "DEADLOCK", f"{count} deadlocks in the last minute", "deadlocks"
        )
    return None


def _stuck_hold_alert(now: datetime) -> Alert | None:
    cutoff = now - timedelta(seconds=hold_grace_seconds())
    count = int(
        _scalar(
            "SELECT COUNT(*) FROM seat_holds WHERE status = 'ACTIVE' AND expires_at < %s", [cutoff]
        )
        or 0
    )
    if count:
        return raise_alert(
            "WARNING", "HOLD_STUCK", f"{count} expired hold(s) are still ACTIVE", "stuck_holds"
        )
    return None


def _backlog_alert(now: datetime) -> Alert | None:
    growth = int(getattr(settings, "WL_BACKLOG_GROWTH", 20))
    since = now - timedelta(minutes=10)
    joined = int(
        _scalar(
            "SELECT COUNT(*) FROM waitlist_queue WHERE queue_type = 'WL' AND enqueued_at > %s",
            [since],
        )
        or 0
    )
    left = int(
        _scalar(
            "SELECT COUNT(*) FROM promotion_history WHERE from_status = 'WL' AND promoted_at > %s",
            [since],
        )
        or 0
    )
    if joined - left > growth:
        return raise_alert(
            "WARNING", "QUEUE_BACKLOG",
            f"Waitlist grew by {joined - left} passengers in 10 minutes", "wl_backlog",
        )  # fmt: skip
    return None


def evaluate_alert_rules(now: datetime | None = None) -> list[Alert]:
    """Evaluate every rule; return the alerts that were newly raised."""
    now = now or timezone.now()
    raised = [
        _latency_alert(now),
        _deadlock_alert(now),
        _stuck_hold_alert(now),
        _backlog_alert(now),
    ]
    return [a for a in raised if a is not None]
