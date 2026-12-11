"""Booking confirmation: paid hold -> CONFIRMED booking with a PNR; RAC / waitlisted bookings.

Both functions run through ``concurrency.run_txn("BOOK", ...)`` and lock inventory rows through
the active strategy.

RAC / WL rules (Module 9 promotes with exactly the same assumptions)
--------------------------------------------------------------------
* ``class_availability.rac_capacity`` counts RAC *passenger positions*. RAC positions are
  numbered from ``next_rac_no``; positions ``2k-1`` and ``2k`` share one side-lower RAC berth
  (``berth_layouts.is_rac_berth``).
* The first passenger of a pair (odd position) takes a fully free RAC berth: its segments become
  BOOKED for that passenger only. The second passenger (even position) shares the same
  ``seat_id`` and changes no inventory row.
* If no RAC berth is free for an odd position the passenger is still RAC (position assigned)
  but has no seat yet (``seat_id`` NULL); Module 9 assigns one on promotion.
* WL positions are numbered from ``next_wl_no`` up to ``wl_limit`` queued passengers.
  A request that fits neither RAC nor WL raises ``NoSeatsAvailable`` (REGRET).
* Booking status: RAC if any RAC and no WL; WAITLISTED if any WL; otherwise CONFIRMED.
* Positions are never renumbered; promotion simply orders by ``queue_position``.
"""

import logging
import time
import uuid
from decimal import ROUND_DOWN, Decimal
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.booking.models import (
    Booking,
    BookingPassenger,
    BookingRequest,
    SeatHold,
    SeatHoldItem,
)
from apps.booking.services.hold import (
    _check_quota_open,
    _fare_quote,
    _load_pax,
    _release_keys,
    _stops,
    pax_key,
    seat_lock_key,
)
from apps.catalog.models import TrainRoute
from apps.catalog.services.availability import invalidate
from apps.concurrency.services import STRATEGIES, SegmentRow, TxnContext, run_txn
from apps.core.enums import (
    BookingStatus,
    HoldStatus,
    PayStatus,
    RequestStatus,
    RunStatus,
    SeatStatus,
)
from apps.core.exceptions import (
    Conflict,
    HoldExpired,
    NoSeatsAvailable,
    NotFound,
    ValidationFailed,
)
from apps.inventory.models import ClassAvailability, Seat, TrainRun
from apps.inventory.services import resolve_journey
from apps.monitoring import metrics
from apps.payments.models import Payment
from apps.realtime import publish
from apps.waitlist.models import WaitlistQueue

logger = logging.getLogger(__name__)
_CENT = Decimal("0.01")

_RAC_BERTHS_SQL = """
SELECT s.seat_id
FROM seats s
JOIN run_coaches rc ON rc.run_coach_id = s.run_coach_id
JOIN coach_types ct ON ct.coach_type_id = rc.coach_type_id
JOIN berth_layouts bl ON bl.coach_type_id = rc.coach_type_id AND bl.berth_no = s.berth_no
WHERE rc.run_id = %(run)s AND ct.class_code = %(cls)s AND s.quota_code = %(quota)s
  AND bl.is_rac_berth
  AND s.seat_id IN (
      SELECT i.seat_id FROM seat_segment_inventory i
      WHERE i.run_id = %(run)s AND i.segment_no >= %(f)s AND i.segment_no < %(t)s
      GROUP BY i.seat_id
      HAVING bool_and(i.status = 'AVAILABLE') AND COUNT(*) = %(t)s - %(f)s)
ORDER BY rc.run_coach_id, s.berth_no
"""


def split_fare(total: Decimal, n: int) -> list[Decimal]:
    """Split ``total`` into ``n`` two-decimal parts that add up exactly (remainder to the first)."""
    each = (total / n).quantize(_CENT, rounding=ROUND_DOWN)
    parts = [each] * n
    parts[0] += total - each * n
    return parts


def _boarding_code(run: TrainRun, from_seq: int) -> str:
    return str(
        TrainRoute.objects.values_list("station_id", flat=True).get(
            train_id=run.train_id, stop_seq=from_seq
        )
    )


def _queue_notifications(pnr: str) -> None:
    """Queue ticket e-mail and SMS (called from ``on_commit``; never breaks the booking)."""
    from apps.booking.tasks import send_sms, send_ticket_email

    send_ticket_email.delay(pnr)
    send_sms.delay(pnr)


# --- confirm ---------------------------------------------------------------------------------
def confirm_booking(hold_id: int, payment_id: int) -> Booking:
    """Turn an ACTIVE, paid hold into a CONFIRMED booking.

    Idempotent: a hold that already has a booking returns it unchanged.

    Raises:
        NotFound: unknown hold or payment.
        HoldExpired: the hold is not ACTIVE or its TTL has passed (Module 10 refunds).
        Conflict: payment belongs to another hold / is not SUCCESS, passengers lost, or the
            held rows are inconsistent.
    """
    cleanup: dict[str, Any] = {}

    def work(ctx: TxnContext) -> Booking:
        hold = SeatHold.objects.select_for_update().filter(pk=hold_id).first()
        if hold is None:
            raise NotFound(f"Hold {hold_id} not found.")
        if (existing := Booking.objects.filter(hold_id=hold_id).first()) is not None:
            return existing
        payment = Payment.objects.select_for_update().filter(pk=payment_id).first()
        if payment is None:
            raise NotFound(f"Payment {payment_id} not found.")
        if payment.hold_id != hold_id or payment.status != PayStatus.SUCCESS:
            raise Conflict(
                "Payment does not match this hold or has not succeeded.",
                code="PAYMENT_MISMATCH",
                details={"payment_status": payment.status},
            )
        if hold.status != HoldStatus.ACTIVE or hold.expires_at <= timezone.now():
            raise HoldExpired(details={"hold_id": hold_id})

        req = BookingRequest.objects.get(pk=hold.request_id)
        ctx.request_id = req.request_id
        run = TrainRun.objects.get(pk=hold.run_id)
        seat_ids = sorted(SeatHoldItem.objects.filter(hold=hold).values_list("seat_id", flat=True))
        strategy = STRATEGIES[ctx.strategy]
        rows = strategy.lock_segments(ctx, hold.run_id, seat_ids, hold.from_seq, hold.to_seq)
        expected = len(seat_ids) * (hold.to_seq - hold.from_seq)
        if len(rows) != expected or any(
            r.status != SeatStatus.HELD or r.hold_id != hold.hold_id for r in rows
        ):
            raise Conflict("Held seats are inconsistent.", code="HOLD_INCONSISTENT")

        pax = _load_pax(hold_id)
        if len(pax) != len(seat_ids):
            raise Conflict("Passenger details expired.", code="PASSENGERS_MISSING")

        booking = Booking.objects.create(
            request=req, hold=hold, user_id=hold.user_id, run_id=hold.run_id,
            travel_class_id=req.travel_class_id, quota_id=req.quota_id,
            boarding_id=_boarding_code(run, hold.from_seq),
            from_seq=hold.from_seq, to_seq=hold.to_seq, pax_count=len(pax),
            booking_status=BookingStatus.CONFIRMED, total_fare=payment.amount, channel=req.channel,
        )  # fmt: skip
        fares = split_fare(payment.amount, len(pax))
        rows_by_seat: dict[int, list[SegmentRow]] = {}
        for r in rows:
            rows_by_seat.setdefault(r.seat_id, []).append(r)
        for seq, (p, fare) in enumerate(zip(pax, fares, strict=True), start=1):
            bp = BookingPassenger.objects.create(
                booking=booking, pax_seq=seq, name=p["name"], age=p["age"], gender=p["gender"],
                berth_preference=p.get("berth_preference") or "NONE",
                concession_code=p.get("concession_code") or None,
                booking_status="CNF", current_status="CNF", seat_id=p["seat_id"], fare=fare,
            )  # fmt: skip
            strategy.apply_update(
                ctx, rows_by_seat[p["seat_id"]], SeatStatus.BOOKED, passenger_id=bp.passenger_id
            )
        hold.status = HoldStatus.CONVERTED
        hold.closed_at = timezone.now()
        hold.save(update_fields=["status", "closed_at"])
        Payment.objects.filter(pk=payment.pk).update(booking=booking)
        BookingRequest.objects.filter(pk=req.pk).update(
            status=RequestStatus.DONE, finished_at=timezone.now()
        )

        coach_of = dict(Seat.objects.filter(pk__in=seat_ids).values_list("seat_id", "run_coach_id"))
        cleanup.update(
            keys=[seat_lock_key(hold.run_id, s, hold.from_seq, hold.to_seq) for s in seat_ids]
            + [pax_key(hold_id)]
        )
        transaction.on_commit(lambda: invalidate(hold.run_id, req.travel_class_id))
        booked_events = [
            publish.SeatEvent(hold.run_id, coach_of[sid], sid, hold.from_seq, hold.to_seq, "BOOKED")
            for sid in seat_ids
        ]
        transaction.on_commit(lambda: publish.seat_batch(booked_events))
        transaction.on_commit(
            lambda: publish.user_event(hold.user_id, "BOOKING_CONFIRMED", {"pnr": booking.pnr})
        )
        transaction.on_commit(lambda: _queue_notifications(booking.pnr), robust=True)
        return booking

    started = time.perf_counter()
    booking = run_txn("BOOK", work)
    if cleanup.get(
        "keys"
    ):  # only set when this call created the booking (not an idempotent replay)
        _release_keys(cleanup["keys"])
        metrics.BOOKING_LATENCY.observe(time.perf_counter() - started)
        metrics.BOOKING_TOTAL.labels("CONFIRMED").inc()
    return booking


# --- waitlisted / RAC booking ---------------------------------------------------------------------
def create_waitlisted_booking(
    user: User,
    *,
    run_id: int,
    from_station: str,
    to_station: str,
    class_code: str,
    passengers: list[dict[str, Any]],
    quota_code: str = "GN",
    payment_id: int | None = None,
    idempotency_key: uuid.UUID | None = None,
) -> Booking:
    """Book RAC / waitlist positions when no berth is free (see the module docstring).

    ``payment_id`` is optional: when given it must be a SUCCESS payment and fixes
    ``total_fare``; otherwise the fare quote for the group is used.

    Raises:
        ValidationFailed, NotFound, Conflict (run closed, quota closed),
        NoSeatsAvailable: RAC and waitlist are both full (REGRET).
    """
    n = len(passengers)
    if not 1 <= n <= 6:
        raise ValidationFailed("Between 1 and 6 passengers are allowed.", code="BAD_PAX_COUNT")
    try:
        run = TrainRun.objects.select_related("train").get(pk=run_id)
    except TrainRun.DoesNotExist as exc:
        raise NotFound(f"Run {run_id} not found.") from exc
    if run.run_status != RunStatus.OPEN:
        raise Conflict(f"Run {run_id} is not open for booking.", code="RUN_NOT_OPEN")
    from_seq, to_seq = resolve_journey(run_id, from_station, to_station)
    stops = _stops(run, from_seq, to_seq)
    _check_quota_open(run, quota_code, stops[from_seq][1])
    fare = _fare_quote(run, class_code, quota_code, stops[to_seq][0] - stops[from_seq][0], n)
    boarding = _boarding_code(run, from_seq)

    def work(ctx: TxnContext) -> Booking:
        total = fare["total"]
        if payment_id is not None:
            payment = Payment.objects.select_for_update().filter(pk=payment_id).first()
            if payment is None or payment.status != PayStatus.SUCCESS:
                raise Conflict("Payment missing or not successful.", code="PAYMENT_MISMATCH")
            total = payment.amount
        try:
            with transaction.atomic():
                req = BookingRequest.objects.create(
                    request_uuid=idempotency_key or uuid.uuid4(), user=user, run_id=run_id,
                    travel_class_id=class_code, quota_id=quota_code, from_seq=from_seq,
                    to_seq=to_seq, pax_count=n, request_type="BOOK", channel="WEB",
                    status=RequestStatus.DONE, started_at=timezone.now(),
                    finished_at=timezone.now(),
                )  # fmt: skip
        except IntegrityError as exc:
            raise Conflict("Idempotency-Key already used.", code="REQUEST_IN_PROGRESS") from exc
        ctx.request_id = req.request_id

        # the class counters are the serialisation point for queue positions
        avail = (
            ClassAvailability.objects.select_for_update()
            .filter(run_id=run_id, travel_class_id=class_code, quota_id=quota_code)
            .first()
        )
        if avail is None:
            raise ValidationFailed("No such class on this run.", code="UNKNOWN_CLASS")
        queue = WaitlistQueue.objects.filter(
            run_id=run_id, class_code=class_code, quota_code=quota_code
        )
        wl_waiting = queue.filter(queue_type="WL").count()
        # strict FIFO: while someone waits on the waitlist, newcomers queue behind them
        rac_free = (
            0 if wl_waiting else max(avail.rac_capacity - queue.filter(queue_type="RAC").count(), 0)
        )
        wl_free = max(avail.wl_limit - wl_waiting, 0)
        if rac_free + wl_free < n:
            raise NoSeatsAvailable(
                "RAC and waitlist are full (regret).",
                details={"status": "REGRET", "rac": rac_free, "wl": wl_free},
            )

        # decide RAC / WL and queue positions
        plan: list[dict[str, Any]] = []
        rac_no, wl_no = avail.next_rac_no, avail.next_wl_no
        for i in range(n):
            if i < rac_free:
                plan.append({"type": "RAC", "pos": rac_no})
                rac_no += 1
            else:
                plan.append({"type": "WL", "pos": wl_no})
                wl_no += 1

        # berths for the first passenger of each RAC pair (odd positions)
        owners = [p for p in plan if p["type"] == "RAC" and p["pos"] % 2 == 1]
        berth_rows: dict[int, list[SegmentRow]] = {}
        strategy = STRATEGIES[ctx.strategy]
        if owners:
            with connection.cursor() as cur:
                cur.execute(
                    _RAC_BERTHS_SQL,
                    {"run": run_id, "cls": class_code, "quota": quota_code,
                     "f": from_seq, "t": to_seq},
                )  # fmt: skip
                free_berths = [r[0] for r in cur.fetchall()][: len(owners)]
            if free_berths:
                locked = strategy.lock_segments(
                    ctx, run_id, free_berths, from_seq, to_seq, skip_locked=True
                )
                by_seat: dict[int, list[SegmentRow]] = {}
                for r in locked:
                    by_seat.setdefault(r.seat_id, []).append(r)
                ok = [
                    s for s in free_berths
                    if len(by_seat.get(s, [])) == to_seq - from_seq
                    and all(r.status == SeatStatus.AVAILABLE for r in by_seat[s])
                ]  # fmt: skip
                berth_rows = {s: by_seat[s] for s in ok}
        free_iter = iter(berth_rows)
        for p in owners:
            p["seat"] = next(free_iter, None)
        pair_seat: dict[int, int | None] = {p["pos"]: p.get("seat") for p in owners}

        statuses = {p["type"] for p in plan}
        booking_status = (
            BookingStatus.WAITLISTED
            if "WL" in statuses
            else BookingStatus.RAC if "RAC" in statuses else BookingStatus.CONFIRMED
        )
        booking = Booking.objects.create(
            request=req, hold=None, user=user, run_id=run_id, travel_class_id=class_code,
            quota_id=quota_code, boarding_id=boarding, from_seq=from_seq, to_seq=to_seq,
            pax_count=n, booking_status=booking_status, total_fare=total, channel=req.channel,
        )  # fmt: skip
        fares = split_fare(total, n)
        for seq, (p, item, fare_part) in enumerate(zip(passengers, plan, fares, strict=True), 1):
            seat_id: int | None = None
            if item["type"] == "RAC":
                pos = item["pos"]
                seat_id = pair_seat.get(pos) if pos % 2 == 1 else pair_seat.get(pos - 1)
                if seat_id is None and pos % 2 == 0:  # partner booked earlier: share its berth
                    earlier = WaitlistQueue.objects.filter(
                        run_id=run_id, class_code=class_code, quota_code=quota_code,
                        queue_type="RAC", queue_position=pos - 1,
                    ).select_related("passenger").first()  # fmt: skip
                    seat_id = earlier.passenger.seat_id if earlier else None
            bp = BookingPassenger.objects.create(
                booking=booking, pax_seq=seq, name=p["name"], age=p["age"], gender=p["gender"],
                berth_preference=p.get("berth_preference") or "NONE",
                concession_code=p.get("concession_code") or None,
                booking_status=item["type"], booking_position=item["pos"],
                current_status=item["type"], current_position=item["pos"],
                seat_id=seat_id, fare=fare_part,
            )  # fmt: skip
            WaitlistQueue.objects.create(
                run_id=run_id, class_code=class_code, quota_code=quota_code,
                queue_type=item["type"], queue_position=item["pos"], passenger=bp,
                from_seq=from_seq, to_seq=to_seq,
            )  # fmt: skip
            if item["type"] == "RAC" and item["pos"] % 2 == 1 and seat_id in berth_rows:
                strategy.apply_update(
                    ctx, berth_rows[seat_id], SeatStatus.BOOKED, passenger_id=bp.passenger_id
                )
        ClassAvailability.objects.filter(
            run_id=run_id, travel_class_id=class_code, quota_id=quota_code
        ).update(next_rac_no=rac_no, next_wl_no=wl_no, version=avail.version + 1)
        if payment_id is not None:
            Payment.objects.filter(pk=payment_id).update(booking=booking)

        transaction.on_commit(lambda: invalidate(run_id, class_code))
        transaction.on_commit(
            lambda: publish.user_event(user.pk, "BOOKING_CONFIRMED", {"pnr": booking.pnr})
        )
        transaction.on_commit(lambda: _queue_notifications(booking.pnr), robust=True)
        return booking

    try:
        created = run_txn("BOOK", work)
    except NoSeatsAvailable:
        metrics.BOOKING_TOTAL.labels("REGRET").inc()
        raise
    metrics.BOOKING_TOTAL.labels(str(created.booking_status)).inc()
    return created


__all__ = ["confirm_booking", "create_waitlisted_booking", "split_fare"]
