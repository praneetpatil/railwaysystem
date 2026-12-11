"""Payment tasks (maintenance queue)."""

import logging
from datetime import timedelta
from typing import Any

from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from apps.core.tasklock import single_instance
from apps.payments.models import Payment, Refund
from apps.payments.services import (
    RefundError,
    handle_captured,
    mark_refund_failed,
    process_refund_now,
)

logger = logging.getLogger(__name__)
MAX_REFUND_RETRIES = 5


@shared_task(  # type: ignore[untyped-decorator]
    bind=True,
    name="payments.process_refund",
    queue="maintenance",
    acks_late=True,
    max_retries=MAX_REFUND_RETRIES,
)
def process_refund(self: Any, refund_id: int) -> str:
    """Refund one ``refunds`` row; retries 5 times with exponential backoff.

    Ends as PROCESSED, or FAILED plus an alert once the retries are used up.
    """
    try:
        return process_refund_now(refund_id)
    except RefundError as exc:
        if self.request.retries >= MAX_REFUND_RETRIES:
            mark_refund_failed(refund_id, str(exc))
            return "FAILED"
        logger.warning("refund retry", extra={"refund_id": refund_id, "error": str(exc)})
        raise self.retry(exc=exc, countdown=min(30 * 2**self.request.retries, 3600)) from exc


@shared_task(name="payments.process_refunds", queue="maintenance", acks_late=True)  # type: ignore[untyped-decorator]
@single_instance("payments.process_refunds")
def process_refunds(min_age_seconds: int = 60) -> dict[str, int]:
    """Retry PENDING refunds older than a minute (every 2 minutes).

    ``refunds`` has no timestamp, so age is taken from the cancellation (or, for late
    payments, from the payment's completion time).
    """
    cutoff = timezone.now() - timedelta(seconds=min_age_seconds)
    pending = Refund.objects.filter(status="PENDING").filter(
        Q(cancellation__cancelled_at__lt=cutoff)
        | Q(cancellation__isnull=True, payment__completed_at__lt=cutoff)
    )
    done = failed = 0
    for refund_id in pending.order_by("refund_id").values_list("refund_id", flat=True)[:200]:
        try:
            process_refund_now(refund_id)
            done += 1
        except RefundError as exc:
            logger.warning(
                "refund still failing", extra={"refund_id": refund_id, "error": str(exc)}
            )
            failed += 1
    return {"processed": done, "failed": failed}


@shared_task(  # type: ignore[untyped-decorator]
    name="payments.retry_confirmations",
    queue="critical",
    acks_late=True,
    soft_time_limit=20,
    time_limit=30,
)
@single_instance("payments.retry_confirmations")
def retry_confirmations(min_age_seconds: int = 30) -> dict[str, int]:
    """Confirm bookings for payments that succeeded but whose confirmation failed (every minute)."""
    cutoff = timezone.now() - timedelta(seconds=min_age_seconds)
    stuck = Payment.objects.filter(
        status="SUCCESS", booking__isnull=True, completed_at__lt=cutoff
    ).order_by("payment_id")
    confirmed = errors = 0
    for payment in stuck[:100]:
        try:
            if handle_captured(payment.payment_id, payment.gateway_txn_ref or ""):
                confirmed += 1
        except Exception:  # noqa: BLE001 - keep going; the next run tries again
            logger.exception("confirmation retry failed", extra={"payment_id": payment.payment_id})
            errors += 1
    return {"confirmed": confirmed, "errors": errors}
