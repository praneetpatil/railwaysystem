"""Expiry of holds whose TTL has passed (Python version of ``fn_release_expired_holds``).

Runs through ``run_txn("EXPIRE")``: expired ACTIVE holds are taken with
``FOR UPDATE SKIP LOCKED`` (a hold that is being confirmed or released right now is simply
skipped and picked up by the next run), their HELD seat-segments become AVAILABLE through the
active locking strategy, still-INITIATED payments become TIMEOUT, and after commit the Redis
keys are deleted, the availability cache is invalidated and users / viewers are notified.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.booking.models import BookingRequest, SeatHold, SeatHoldItem
from apps.booking.services.hold import _release_keys, pax_key, seat_lock_key
from apps.catalog.services.availability import invalidate
from apps.concurrency.services import STRATEGIES, TxnContext, run_txn
from apps.core.enums import HoldStatus, PayStatus, SeatStatus
from apps.inventory.models import Seat
from apps.payments.models import Payment
from apps.realtime import publish

logger = logging.getLogger(__name__)
BATCH_SIZE = 500


@dataclass
class ExpireResult:
    """Outcome of :func:`expire_holds`."""

    expired: int = 0
    seats_freed: int = 0
    hold_ids: list[int] = field(default_factory=list)

    def as_dict(self) -> dict[str, int]:
        """Counts for task logs."""
        return {"expired": self.expired, "seats_freed": self.seats_freed}


def expire_holds(batch_size: int = BATCH_SIZE, now: datetime | None = None) -> ExpireResult:
    """Release up to ``batch_size`` expired ACTIVE holds; idempotent and safe to run in parallel."""
    now = now or timezone.now()
    result = ExpireResult()
    redis_keys: list[str] = []

    def work(ctx: TxnContext) -> None:
        result.expired, result.seats_freed, result.hold_ids = 0, 0, []
        redis_keys.clear()
        strategy = STRATEGIES[ctx.strategy]
        holds = list(
            SeatHold.objects.select_for_update(skip_locked=True)
            .filter(status=HoldStatus.ACTIVE, expires_at__lt=now)
            .order_by("hold_id")[:batch_size]
        )
        if not holds:
            return
        classes: dict[int, str] = dict(
            BookingRequest.objects.filter(pk__in=[h.request_id for h in holds]).values_list(
                "request_id", "travel_class_id"
            )
        )
        notices: list[tuple[int, int]] = []
        seat_events: list[tuple[SeatHold, list[int]]] = []
        for hold in holds:
            seat_ids = sorted(
                SeatHoldItem.objects.filter(hold=hold).values_list("seat_id", flat=True)
            )
            rows = strategy.lock_segments(ctx, hold.run_id, seat_ids, hold.from_seq, hold.to_seq)
            mine = [r for r in rows if r.status == SeatStatus.HELD and r.hold_id == hold.hold_id]
            strategy.apply_update(ctx, mine, SeatStatus.AVAILABLE, hold_id=None)
            SeatHold.objects.filter(pk=hold.pk).update(status=HoldStatus.EXPIRED, closed_at=now)
            Payment.objects.filter(hold_id=hold.hold_id, status=PayStatus.INITIATED).update(
                status=PayStatus.TIMEOUT, completed_at=now
            )
            redis_keys.extend(
                [seat_lock_key(hold.run_id, s, hold.from_seq, hold.to_seq) for s in seat_ids]
                + [pax_key(hold.hold_id)]
            )
            result.expired += 1
            result.seats_freed += len({r.seat_id for r in mine})
            result.hold_ids.append(hold.hold_id)
            notices.append((hold.user_id, hold.hold_id))
            seat_events.append((hold, seat_ids))

        all_seats = {s for _, ids in seat_events for s in ids}
        coach_of = dict(
            Seat.objects.filter(pk__in=all_seats).values_list("seat_id", "run_coach_id")
        )
        for run_id, cls in {(h.run_id, classes[h.request_id]) for h in holds}:
            transaction.on_commit(lambda r=run_id, c=cls: invalidate(r, c))  # type: ignore[misc]
        expired_events = [
            publish.SeatEvent(h.run_id, coach_of[sid], sid, h.from_seq, h.to_seq, "AVAILABLE")
            for h, ids in seat_events
            for sid in ids
        ]
        transaction.on_commit(lambda: publish.seat_batch(expired_events))
        for user_id, hold_id in notices:
            transaction.on_commit(
                lambda u=user_id, h=hold_id: publish.user_event(  # type: ignore[misc]
                    u, "HOLD_EXPIRED", {"hold_id": h}
                )
            )
        transaction.on_commit(lambda: _release_keys(list(redis_keys)))

    if not SeatHold.objects.filter(status=HoldStatus.ACTIVE, expires_at__lt=now).exists():
        return result  # nothing due: no transaction, no transaction_log row every 30 seconds
    run_txn("EXPIRE", work)
    if result.expired:
        logger.info("holds.expired", extra={"expired": result.expired, "seats": result.seats_freed})
    return result
