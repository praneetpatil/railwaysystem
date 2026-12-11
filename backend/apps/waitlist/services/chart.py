"""Chart preparation: runs 4 hours before departure; remaining waitlisted passengers are dropped.

RAC passengers stay RAC. Dropped WL passengers get a ``cancellations`` row (cancelled by the
booking's owner, reason ``CHART_DROPPED``), status CAN, and a refund of the full fare; a
booking whose passengers are all dropped becomes ``CHART_DROPPED``.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.booking.models import BookingPassenger
from apps.catalog.services.availability import invalidate
from apps.concurrency.services import TxnContext, run_txn
from apps.core.enums import BookingStatus, RunStatus
from apps.core.exceptions import Conflict, NotFound
from apps.inventory.models import ClassAvailability, TrainRun
from apps.realtime import publish
from apps.waitlist.models import Cancellation, WaitlistQueue
from apps.waitlist.services.cancel import record_refund
from apps.waitlist.services.refund import compute_refund
from apps.waitlist.services.status import recompute_booking_status
from apps.waitlist.services.timing import departure_at

logger = logging.getLogger(__name__)
CHART_LEAD = timedelta(hours=4)


@dataclass
class ChartResult:
    """Outcome of :func:`prepare_chart`."""

    run_id: int
    already_charted: bool
    dropped: int
    refunds: int


def prepare_chart(run_id: int, *, now: datetime | None = None, force: bool = False) -> ChartResult:
    """Prepare the chart of a run.

    Allowed from 4 hours before departure until departure (``force`` skips the window).
    Idempotent: a CHARTED run returns ``already_charted=True``.

    Raises:
        NotFound: unknown run.
        Conflict: too early (``CHART_TOO_EARLY``), already departed (``RUN_DEPARTED``) or the
            run is not OPEN.
    """
    now = now or timezone.now()
    result = ChartResult(run_id, False, 0, 0)
    classes: set[str] = set()
    notices: list[tuple[int, str]] = []

    def work(ctx: TxnContext) -> None:
        result.already_charted, result.dropped, result.refunds = False, 0, 0
        classes.clear()
        notices.clear()
        # lock order shared with cancel/promote: class counters first, then the run
        list(
            ClassAvailability.objects.select_for_update()
            .filter(run_id=run_id)
            .order_by("travel_class_id", "quota_id")
        )
        run = TrainRun.objects.select_for_update().select_related("train").filter(pk=run_id).first()
        if run is None:
            raise NotFound(f"Run {run_id} not found.")
        if run.run_status == RunStatus.CHARTED:
            result.already_charted = True
            return
        if run.run_status != RunStatus.OPEN:
            raise Conflict(f"Run {run_id} is {run.run_status}.", code="RUN_NOT_OPEN")
        departure = departure_at(run, 1)
        if not force:
            if now >= departure:
                raise Conflict("The train has already departed.", code="RUN_DEPARTED")
            if now < departure - CHART_LEAD:
                raise Conflict(
                    "The chart can only be prepared 4 hours before departure.",
                    code="CHART_TOO_EARLY",
                    details={"opens_at": (departure - CHART_LEAD).isoformat()},
                )

        entries = list(
            WaitlistQueue.objects.select_for_update()
            .filter(run_id=run_id, queue_type="WL")
            .order_by("class_code", "quota_code", "queue_position")
            .select_related("passenger__booking")
        )
        touched: set[str] = set()
        for e in entries:
            p = e.passenger
            booking = p.booking
            WaitlistQueue.objects.filter(pk=e.pk).delete()
            BookingPassenger.objects.filter(pk=p.pk).update(
                current_status="CAN", current_position=None, seat_id=None
            )
            cancellation = Cancellation.objects.create(
                booking=booking, passenger_id=p.passenger_id, cancelled_by_id=booking.user_id,
                reason="CHART_DROPPED", status_before="WL", freed_seat_id=None,
            )  # fmt: skip
            quote = compute_refund(
                fare=p.fare, class_code=booking.travel_class_id, quota_code=booking.quota_id,
                status_before="WL", hours_before_departure=0, chart_dropped=True,
            )  # fmt: skip
            if record_refund(booking=booking, passenger=p, cancellation=cancellation, quote=quote):
                result.refunds += 1
            touched.add(booking.pk)
            classes.add(booking.travel_class_id)
            result.dropped += 1
        for pnr in touched:
            recompute_booking_status(pnr, all_cancelled_as=BookingStatus.CHART_DROPPED.value)
            booking_user = next(
                e.passenger.booking.user_id for e in entries if e.passenger.booking_id == pnr
            )
            notices.append((booking_user, pnr))

        TrainRun.objects.filter(pk=run_id).update(
            run_status=RunStatus.CHARTED, chart_prepared=True, chart_prepared_at=now
        )
        ClassAvailability.objects.filter(run_id=run_id).update(version=F("version") + 1)
        for cls in set(classes) | set(
            ClassAvailability.objects.filter(run_id=run_id).values_list(
                "travel_class_id", flat=True
            )
        ):
            transaction.on_commit(lambda cls=cls: invalidate(run_id, cls))  # type: ignore[misc]
        for user_id, pnr in notices:
            transaction.on_commit(
                lambda u=user_id, n=pnr: publish.user_event(  # type: ignore[misc]
                    u, "BOOKING_CANCELLED", {"pnr": n, "reason": "CHART_DROPPED"}
                )
            )

    run_txn("CANCEL", work)
    logger.info("chart.prepared", extra={"run_id": run_id, "dropped": result.dropped})
    return result


def prepare_due_charts(now: datetime | None = None) -> list[int]:
    """Chart every OPEN run that departs within the next 4 hours (called by beat, Module 11)."""
    now = now or timezone.now()
    charted: list[int] = []
    horizon = now.date() + timedelta(days=2)
    for run in TrainRun.objects.filter(
        run_status=RunStatus.OPEN,
        journey_date__lte=horizon,
        journey_date__gte=now.date() - timedelta(days=3),
    ).order_by("run_id"):
        departure = departure_at(run, 1)
        if departure - CHART_LEAD <= now < departure:
            prepare_chart(run.run_id, now=now)
            charted.append(run.run_id)
    return charted
