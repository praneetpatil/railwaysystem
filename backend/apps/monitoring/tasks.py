"""Monitoring tasks (maintenance queue): invariant checks, metric snapshots, log cleanup."""

from celery import shared_task

from apps.core.tasklock import single_instance
from apps.monitoring import services


@shared_task(  # type: ignore[untyped-decorator]
    name="monitoring.run_invariant_checks", queue="maintenance", acks_late=True, soft_time_limit=50
)
@single_instance("monitoring.run_invariant_checks")
def run_invariant_checks() -> dict[str, int]:
    """Check the booking invariants (every 60 s)."""
    return services.run_all_checks().as_dict()


@shared_task(  # type: ignore[untyped-decorator]
    name="monitoring.snapshot_metrics", queue="maintenance", acks_late=True, soft_time_limit=10
)
@single_instance("monitoring.snapshot_metrics", ttl=30)
def snapshot_metrics() -> dict[str, int | str]:
    """Write one ``metrics_snapshots`` row (every 15 s)."""
    snap = services.snapshot_metrics()
    return {
        "snapshot_id": snap.snapshot_id,
        "commits": snap.commits or 0,
        "aborts": snap.aborts or 0,
    }


@shared_task(name="monitoring.cleanup_logs", queue="maintenance", acks_late=True)  # type: ignore[untyped-decorator]
@single_instance("monitoring.cleanup_logs", ttl=600)
def cleanup_logs() -> int:
    """Delete lock events older than 14 days (daily at 02:30 IST); returns the count."""
    return services.cleanup_old_lock_events()


@shared_task(  # type: ignore[untyped-decorator]
    name="monitoring.evaluate_alerts", queue="maintenance", acks_late=True, soft_time_limit=50
)
@single_instance("monitoring.evaluate_alerts")
def evaluate_alerts() -> int:
    """Evaluate the alert rules (every 60 s); returns how many new alerts were raised."""
    from apps.monitoring.alerts import evaluate_alert_rules

    return len(evaluate_alert_rules())
