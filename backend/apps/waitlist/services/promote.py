"""Promotion of RAC and waitlisted passengers after seats or RAC places are released.

Rules (strictly FIFO by ``queue_position``)
-------------------------------------------
1. RAC -> CNF: walk the RAC queue in position order; each passenger takes a berth that is
   fully AVAILABLE for their own journey range (preference-aware). A passenger whose range does
   not fit is skipped, so a later passenger may be promoted only if that does not overtake an
   earlier one whose range also fits (earlier passengers are always tried first). Their old RAC
   berth share is released (see ``racberth``).
2. WL -> RAC: with the freed RAC places (``rac_capacity`` minus RAC passengers), walk the waitlist
   in order and give each passenger the next RAC position (never renumbering anyone); odd
   positions try to take a free RAC berth, even positions share the berth of position-1.
3. Repeat until nothing changes. Everything runs in one ``PROMOTE`` transaction holding the
   ``class_availability`` row lock, so two workers can never promote the same passenger.
"""

import logging
from dataclasses import dataclass

from django.db import connection, transaction
from django.db.models import F

from apps.booking.models import BookingPassenger
from apps.booking.services.allocation import Candidate, Pax, allocate
from apps.booking.services.confirm import _RAC_BERTHS_SQL
from apps.booking.services.hold import _CANDIDATES_SQL
from apps.catalog.services.availability import invalidate
from apps.concurrency.services import STRATEGIES, SegmentRow, TxnContext, run_txn
from apps.core.enums import SeatStatus
from apps.inventory.models import ClassAvailability, Seat
from apps.realtime import publish
from apps.waitlist.models import PromotionHistory, WaitlistQueue
from apps.waitlist.services.racberth import release_rac_berth
from apps.waitlist.services.status import recompute_booking_status

logger = logging.getLogger(__name__)
MAX_PASSES = 500


@dataclass
class Promotion:
    """One promotion that happened."""

    passenger_id: int
    pnr: str
    user_id: int
    from_status: str
    from_position: int
    to_status: str
    to_position: int | None
    to_seat_id: int | None
    from_seq: int = 0
    to_seq: int = 0


def _lock_free(
    ctx: TxnContext, run_id: int, seat_ids: list[int], from_seq: int, to_seq: int
) -> dict[int, list[SegmentRow]]:
    """Lock the seats' rows; return those seats that are fully AVAILABLE for the range."""
    rows = STRATEGIES[ctx.strategy].lock_segments(
        ctx, run_id, seat_ids, from_seq, to_seq, skip_locked=True
    )
    by_seat: dict[int, list[SegmentRow]] = {}
    for r in rows:
        by_seat.setdefault(r.seat_id, []).append(r)
    return {
        s: rs
        for s, rs in by_seat.items()
        if len(rs) == to_seq - from_seq and all(r.status == SeatStatus.AVAILABLE for r in rs)
    }


def _free_seat_for(
    ctx: TxnContext, p: BookingPassenger, e: WaitlistQueue, class_code: str, quota_code: str
) -> tuple[int, list[SegmentRow]] | None:
    """A fully free berth for the passenger's journey, locked, or None."""
    excluded: set[int] = set()
    for _ in range(5):
        with connection.cursor() as cur:
            cur.execute(
                _CANDIDATES_SQL,
                {"run": e.run_id, "cls": class_code, "quota": quota_code,
                 "f": e.from_seq, "t": e.to_seq},
            )  # fmt: skip
            candidates = [
                Candidate(r[0], r[1], r[2], r[3], r[4])
                for r in cur.fetchall()
                if r[0] not in excluded
            ]
        pax = [Pax(0, int(p.age), str(p.berth_preference))]
        plan = allocate(candidates, pax, quota_code)
        if plan is None:
            return None
        seat = plan[0]
        free = _lock_free(ctx, e.run_id, [seat], e.from_seq, e.to_seq)
        if seat in free:
            return seat, free[seat]
        excluded.add(seat)
    return None


def _free_rac_berth(
    ctx: TxnContext, e: WaitlistQueue, class_code: str, quota_code: str
) -> tuple[int, list[SegmentRow]] | None:
    with connection.cursor() as cur:
        cur.execute(
            _RAC_BERTHS_SQL,
            {
                "run": e.run_id,
                "cls": class_code,
                "quota": quota_code,
                "f": e.from_seq,
                "t": e.to_seq,
            },
        )
        seats = [r[0] for r in cur.fetchall()][:5]
    for seat in seats:
        free = _lock_free(ctx, e.run_id, [seat], e.from_seq, e.to_seq)
        if seat in free:
            return seat, free[seat]
    return None


def _queue(run_id: int, class_code: str, quota_code: str, queue_type: str) -> list[WaitlistQueue]:
    return list(
        WaitlistQueue.objects.select_for_update()
        .filter(run_id=run_id, class_code=class_code, quota_code=quota_code, queue_type=queue_type)
        .order_by("queue_position")
        .select_related("passenger__booking")
    )


def _promote_rac_to_cnf(
    ctx: TxnContext,
    run_id: int,
    class_code: str,
    quota_code: str,
    cancellation_id: int,
    out: list[Promotion],
    touched: set[str],
) -> bool:
    strategy = STRATEGIES[ctx.strategy]
    changed = False
    for e in _queue(run_id, class_code, quota_code, "RAC"):
        p = e.passenger
        found = _free_seat_for(ctx, p, e, class_code, quota_code)
        if found is None:
            continue  # does not fit: the next passenger is tried (never overtaking a fitting one)
        seat_id, rows = found
        strategy.apply_update(ctx, rows, SeatStatus.BOOKED, passenger_id=p.passenger_id)
        if p.seat_id is not None:
            release_rac_berth(
                ctx, run_id=run_id, seat_id=p.seat_id, passenger_id=p.passenger_id,
                from_seq=e.from_seq, to_seq=e.to_seq,
            )  # fmt: skip
        BookingPassenger.objects.filter(pk=p.pk).update(
            current_status="CNF", current_position=None, seat_id=seat_id
        )
        WaitlistQueue.objects.filter(pk=e.pk).delete()
        PromotionHistory.objects.create(
            cancellation_id=cancellation_id, passenger_id=p.passenger_id, from_status="RAC",
            from_position=e.queue_position, to_status="CNF", to_seat_id=seat_id,
        )  # fmt: skip
        out.append(
            Promotion(p.passenger_id, p.booking_id, p.booking.user_id, "RAC", e.queue_position,
                      "CNF", None, seat_id, e.from_seq, e.to_seq)
        )  # fmt: skip
        touched.add(p.booking_id)
        changed = True
    return changed


def _promote_wl_to_rac(
    ctx: TxnContext,
    ca: ClassAvailability,
    next_rac: list[int],
    cancellation_id: int,
    out: list[Promotion],
    touched: set[str],
) -> bool:
    run_id, class_code, quota_code = ca.run_id, ca.travel_class_id, ca.quota_id
    strategy = STRATEGIES[ctx.strategy]
    rac_count = WaitlistQueue.objects.filter(
        run_id=run_id, class_code=class_code, quota_code=quota_code, queue_type="RAC"
    ).count()
    free = max(ca.rac_capacity - rac_count, 0)
    changed = False
    for e in _queue(run_id, class_code, quota_code, "WL"):
        if free <= 0:
            break
        p = e.passenger
        pos = next_rac[0]
        next_rac[0] += 1
        free -= 1
        seat_id: int | None = None
        if pos % 2 == 1:
            found = _free_rac_berth(ctx, e, class_code, quota_code)
            if found is not None:
                seat_id, rows = found
                strategy.apply_update(ctx, rows, SeatStatus.BOOKED, passenger_id=p.passenger_id)
        else:
            partner = (
                WaitlistQueue.objects.filter(
                    run_id=run_id, class_code=class_code, quota_code=quota_code,
                    queue_type="RAC", queue_position=pos - 1,
                ).select_related("passenger").first()
            )  # fmt: skip
            seat_id = partner.passenger.seat_id if partner else None
        WaitlistQueue.objects.filter(pk=e.pk).update(queue_type="RAC", queue_position=pos)
        BookingPassenger.objects.filter(pk=p.pk).update(
            current_status="RAC", current_position=pos, seat_id=seat_id
        )
        PromotionHistory.objects.create(
            cancellation_id=cancellation_id, passenger_id=p.passenger_id, from_status="WL",
            from_position=e.queue_position, to_status="RAC", to_seat_id=seat_id,
        )  # fmt: skip
        out.append(
            Promotion(p.passenger_id, p.booking_id, p.booking.user_id, "WL", e.queue_position,
                      "RAC", pos, seat_id, e.from_seq, e.to_seq)
        )  # fmt: skip
        touched.add(p.booking_id)
        changed = True
    return changed


def promote_after_release(
    run_id: int, class_code: str, quota_code: str, cancellation_id: int
) -> list[Promotion]:
    """Promote RAC/WL passengers as far as the released capacity allows.

    Args:
        run_id / class_code / quota_code: the queue to work on.
        cancellation_id: the cancellation that caused the release (recorded in
            ``promotion_history``).

    Returns:
        The promotions that were committed (empty if nothing fit).
    """
    promos: list[Promotion] = []

    def work(ctx: TxnContext) -> None:
        promos.clear()
        ca = (
            ClassAvailability.objects.select_for_update()
            .filter(run_id=run_id, travel_class_id=class_code, quota_id=quota_code)
            .first()
        )
        if ca is None:
            return
        next_rac = [ca.next_rac_no]
        touched: set[str] = set()
        for _ in range(MAX_PASSES):
            a = _promote_rac_to_cnf(ctx, run_id, class_code, quota_code, cancellation_id,
                                    promos, touched)  # fmt: skip
            b = _promote_wl_to_rac(ctx, ca, next_rac, cancellation_id, promos, touched)
            if not (a or b):
                break
        if not promos:
            return
        ClassAvailability.objects.filter(
            run_id=run_id, travel_class_id=class_code, quota_id=quota_code
        ).update(next_rac_no=next_rac[0], version=F("version") + 1)
        for pnr in touched:
            recompute_booking_status(pnr)

        cnf_seats = [x.to_seat_id for x in promos if x.to_status == "CNF" and x.to_seat_id]
        coach_of = dict(
            Seat.objects.filter(pk__in=cnf_seats).values_list("seat_id", "run_coach_id")
        )
        done = list(promos)
        transaction.on_commit(lambda: invalidate(run_id, class_code))
        for x in done:
            transaction.on_commit(
                lambda x=x: publish.user_event(  # type: ignore[misc]
                    x.user_id,
                    "WAITLIST_PROMOTED",
                    {"pnr": x.pnr, "from": f"{x.from_status}/{x.from_position}",
                     "to": x.to_status, "position": x.to_position},
                )
            )  # fmt: skip
        promoted_events = [
            publish.SeatEvent(
                run_id, coach_of[x.to_seat_id], x.to_seat_id, x.from_seq, x.to_seq, "BOOKED"
            )
            for x in done
            if x.to_status == "CNF" and x.to_seat_id
        ]
        transaction.on_commit(lambda: publish.seat_batch(promoted_events))
        transaction.on_commit(lambda: _queue_emails(sorted({x.pnr for x in done})), robust=True)

    run_txn("PROMOTE", work)
    logger.info(
        "promotion.done",
        extra={"run_id": run_id, "class": class_code, "promoted": len(promos)},
    )
    return promos


def _queue_emails(pnrs: list[str]) -> None:
    from apps.booking.tasks import send_ticket_email

    for pnr in pnrs:
        send_ticket_email.delay(pnr)


__all__ = ["Promotion", "promote_after_release"]
