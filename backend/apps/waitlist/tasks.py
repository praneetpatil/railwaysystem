"""Celery tasks: promotion (critical queue) and charting (maintenance queue)."""

from typing import Any

from celery import shared_task

from apps.core.tasklock import single_instance
from apps.waitlist.services.chart import prepare_chart, prepare_due_charts
from apps.waitlist.services.promote import promote_after_release


@shared_task(  # type: ignore[untyped-decorator]
    name="waitlist.promote", queue="critical", acks_late=True, soft_time_limit=20, time_limit=30
)
def promote_waitlist(run_id: int, class_code: str, quota_code: str, cancellation_id: int) -> int:
    """Promote RAC/WL passengers; returns how many were promoted."""
    return len(promote_after_release(run_id, class_code, quota_code, cancellation_id))


@shared_task(name="waitlist.prepare_chart", queue="maintenance", acks_late=True)  # type: ignore[untyped-decorator]
def prepare_chart_task(run_id: int) -> dict[str, Any]:
    """Chart one run."""
    r = prepare_chart(run_id)
    return {"run_id": r.run_id, "dropped": r.dropped, "already_charted": r.already_charted}


@shared_task(name="waitlist.prepare_charts", queue="maintenance", acks_late=True)  # type: ignore[untyped-decorator]
@single_instance("waitlist.prepare_charts")
def prepare_charts() -> list[int]:
    """Chart every run departing within 4 hours (scheduled every 5 minutes in Module 11)."""
    return prepare_due_charts()
