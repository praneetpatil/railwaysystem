"""Cancellation of whole or partial bookings, refunds, and the promotion trigger."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.booking.models import Booking, BookingPassenger
from apps.catalog.services.availability import invalidate
from apps.concurrency.services import STRATEGIES, TxnContext, run_txn
from apps.core.enums import RunStatus, SeatStatus
from apps.core.exceptions import Conflict, NotFound, ValidationFailed
from apps.inventory.models import ClassAvailability, Seat, TrainRun
from apps.payments.models import Payment, Refund
from apps.realtime import publish
from apps.waitlist.models import Cancellation, WaitlistQueue
from apps.waitlist.services.racberth import release_rac_berth
from apps.waitlist.services.refund import RefundQuote, compute_refund
from apps.waitlist.services.status import recompute_booking_status
from apps.waitlist.services.timing import departure_at, hours_until

logger = logging.getLogger(__name__)


@dataclass
class CancelledPassenger:
    """One cancelled passenger in a :class:`CancelResult`."""

    passenger_id: int
    pax_seq: int
    status_before: str
    freed_seat_id: int | None
    cancellation_id: int
    cancellation_charge: Decimal
    refund_amount: Decimal
    refund_id: int | None


@dataclass
class CancelResult:
    """Outcome of :func:`cancel_passengers`."""

    pnr: str
    booking_status: str
    passengers: list[CancelledPassenger] = field(default_factory=list)


def record_refund(
    *,
    booking: Booking,
    passenger: BookingPassenger,
    cancellation: Cancellation,
    quote: RefundQuote,
) -> Refund | None:
    """Insert a ``refunds`` row for the booking's successful payment (if there is one).

    Zero refunds are stored as PROCESSED; others are PENDING and queued for
    ``payments.tasks.process_refund`` after commit.
    """
    payment = (
        Payment.objects.filter(booking_id=booking.pk, status="SUCCESS")
        .order_by("payment_id")
        .first()
    )
    if payment is None:
        logger.info("no payment to refund", extra={"pnr": booking.pk})
        return None
    pending = quote.refund_amount > 0
    refund = Refund.objects.create(
        cancellation=cancellation,
        payment=payment,
        cancellation_charge=quote.cancellation_charge,
        refund_amount=quote.refund_amount,
        status="PENDING" if pending else "PROCESSED",
        processed_at=None if pending else timezone.now(),
    )
    if pending:
        from apps.payments.tasks import process_refund

        transaction.on_commit(lambda: process_refund.delay(refund.refund_id), robust=True)
    return refund


def preview_cancellation(
    pnr: str, passenger_ids: list[int] | None = None, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Refund estimate per passenger without changing anything."""
    booking = Booking.objects.select_related("run").filter(pk=pnr).first()
    if booking is None:
        raise NotFound(f"PNR {pnr} not found.")
    now = now or timezone.now()
    hours = hours_until(departure_at(booking.run, booking.from_seq), now)
    out = []
    for p in BookingPassenger.objects.filter(booking=booking).order_by("pax_seq"):
        if p.current_status == "CAN" or (passenger_ids and p.passenger_id not in passenger_ids):
            continue
        q = compute_refund(
            fare=p.fare, class_code=booking.travel_class_id, quota_code=booking.quota_id,
            status_before=p.current_status, hours_before_departure=hours,
        )  # fmt: skip
        out.append(
            {
                "passenger_id": p.passenger_id,
                "pax_seq": p.pax_seq,
                "name": p.name,
                "status": p.current_status,
                "fare": p.fare,
                "cancellation_charge": q.cancellation_charge,
                "refund_amount": q.refund_amount,
                "rule": q.rule,
            }
        )
    return out


def cancel_passengers(
    actor: User,
    pnr: str,
    passenger_ids: list[int] | None = None,
    reason: str | None = None,
    now: datetime | None = None,
) -> CancelResult:
    """Cancel some or all active passengers of a booking.

    CNF passengers free their seat-segments, RAC/WL passengers leave the queue (the other
    positions are NOT renumbered). Each cancellation gets a ``cancellations`` row and a
    ``refunds`` row (if the booking was paid). Promotion of RAC/WL passengers is queued after
    commit.

    Raises:
        NotFound: unknown PNR.
        ValidationFailed: passenger ids not in the booking / nothing left to cancel.
        Conflict: the run is already charted or departed (code ``CHART_PREPARED``).
    """
    first = Booking.objects.select_related("run").filter(pk=pnr).first()
    if first is None:
        raise NotFound(f"PNR {pnr} not found.")
    now = now or timezone.now()
    result = CancelResult(pnr=pnr, booking_status=first.booking_status)
    after: dict[str, Any] = {}

    def work(ctx: TxnContext) -> CancelResult:
        # same lock order as promotion and charting: class counters first, then the booking
        ClassAvailability.objects.select_for_update().filter(
            run_id=first.run_id, travel_class_id=first.travel_class_id, quota_id=first.quota_id
        ).first()
        booking = Booking.objects.select_for_update().select_related("run").get(pk=pnr)
        run_status = TrainRun.objects.values_list("run_status", flat=True).get(pk=booking.run_id)
        if run_status in (RunStatus.CHARTED, RunStatus.DEPARTED):
            raise Conflict(
                "The chart is prepared; this ticket can no longer be cancelled online.",
                code="CHART_PREPARED",
            )
        everyone = list(BookingPassenger.objects.filter(booking=booking).order_by("pax_seq"))
        known = {p.passenger_id for p in everyone}
        if passenger_ids and (unknown := set(passenger_ids) - known):
            raise ValidationFailed(
                "Some passengers are not part of this booking.",
                code="INVALID_PASSENGERS",
                details={"passenger_ids": sorted(unknown)},
            )
        wanted = set(passenger_ids) if passenger_ids else known
        targets = [p for p in everyone if p.current_status != "CAN" and p.passenger_id in wanted]
        if not targets:
            raise ValidationFailed("Nothing left to cancel.", code="NOTHING_TO_CANCEL")

        batch_ids = {p.passenger_id for p in targets}
        hours = hours_until(departure_at(booking.run, booking.from_seq), now)
        strategy = STRATEGIES[ctx.strategy]
        freed_seats: list[int] = []
        trigger: int | None = None

        for p in targets:
            status_before = str(p.current_status)
            freed: int | None = None
            if status_before == "CNF":
                assert p.seat_id is not None
                rows = strategy.lock_segments(
                    ctx, booking.run_id, [p.seat_id], booking.from_seq, booking.to_seq
                )
                mine = [
                    r for r in rows
                    if r.status == SeatStatus.BOOKED and r.passenger_id == p.passenger_id
                ]  # fmt: skip
                if len(mine) != booking.to_seq - booking.from_seq:
                    raise Conflict("Booked seat is inconsistent.", code="SEAT_INCONSISTENT")
                strategy.apply_update(ctx, mine, SeatStatus.AVAILABLE, passenger_id=None)
                freed = p.seat_id
            else:
                WaitlistQueue.objects.filter(passenger=p).delete()
                if status_before == "RAC" and p.seat_id is not None:
                    freed = release_rac_berth(
                        ctx,
                        run_id=booking.run_id,
                        seat_id=p.seat_id,
                        passenger_id=p.passenger_id,
                        from_seq=booking.from_seq,
                        to_seq=booking.to_seq,
                        exclude_ids=batch_ids,
                    )
            BookingPassenger.objects.filter(pk=p.pk).update(
                current_status="CAN", current_position=None, seat_id=None
            )
            cancellation = Cancellation.objects.create(
                booking=booking, passenger_id=p.passenger_id, cancelled_by=actor, reason=reason,
                status_before=status_before, freed_seat_id=freed,
            )  # fmt: skip
            quote = compute_refund(
                fare=p.fare, class_code=booking.travel_class_id, quota_code=booking.quota_id,
                status_before=status_before, hours_before_departure=hours,
            )  # fmt: skip
            refund = record_refund(
                booking=booking, passenger=p, cancellation=cancellation, quote=quote
            )
            result.passengers.append(
                CancelledPassenger(
                    p.passenger_id,
                    p.pax_seq,
                    status_before,
                    freed,
                    cancellation.cancellation_id,
                    quote.cancellation_charge,
                    quote.refund_amount,
                    refund.refund_id if refund else None,
                )
            )
            if freed is not None:
                freed_seats.append(freed)
            if status_before in ("CNF", "RAC") and trigger is None:
                trigger = cancellation.cancellation_id

        result.booking_status = recompute_booking_status(pnr)
        ctx.request_id = booking.request_id
        after.update(
            run_id=booking.run_id, class_code=booking.travel_class_id,
            quota_code=booking.quota_id, user_id=booking.user_id, trigger=trigger,
            seats=freed_seats, from_seq=booking.from_seq, to_seq=booking.to_seq,
        )  # fmt: skip
        coach_of = dict(
            Seat.objects.filter(pk__in=freed_seats).values_list("seat_id", "run_coach_id")
        )
        transaction.on_commit(lambda: invalidate(booking.run_id, booking.travel_class_id))
        cancelled_events = [
            publish.SeatEvent(
                booking.run_id, coach_of[sid], sid, booking.from_seq, booking.to_seq, "AVAILABLE"
            )
            for sid in freed_seats
        ]
        transaction.on_commit(lambda: publish.seat_batch(cancelled_events))
        transaction.on_commit(
            lambda: publish.user_event(
                booking.user_id, "BOOKING_CANCELLED", {"pnr": pnr, "status": result.booking_status}
            )
        )
        if trigger is not None:
            transaction.on_commit(lambda: _queue_promotion(after), robust=True)
        return result

    return run_txn("CANCEL", work)


def _queue_promotion(info: dict[str, Any]) -> None:
    from apps.waitlist.tasks import promote_waitlist

    promote_waitlist.delay(info["run_id"], info["class_code"], info["quota_code"], info["trigger"])
