"""Inventory tasks (maintenance queue)."""

from celery import shared_task

from apps.core.tasklock import single_instance
from apps.inventory.services import open_due_runs


@shared_task(name="inventory.open_runs", queue="maintenance", acks_late=True)  # type: ignore[untyped-decorator]
@single_instance("inventory.open_runs")
def open_runs(days_ahead: int = 60) -> list[int]:
    """Open SCHEDULED runs whose booking window has started (every 10 minutes)."""
    return open_due_runs(days_ahead=days_ahead)
