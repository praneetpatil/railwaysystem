"""RAC berth hand-over shared by cancellation and promotion.

The inventory rows of a shared RAC berth belong to the first passenger of the pair (the
"owner"). When the owner leaves, the segments inside the other passenger's journey pass to
that passenger; the remaining segments (if any) become AVAILABLE.
"""

from apps.booking.models import BookingPassenger
from apps.concurrency.services import STRATEGIES, TxnContext
from apps.core.enums import SeatStatus


def release_rac_berth(
    ctx: TxnContext,
    *,
    run_id: int,
    seat_id: int,
    passenger_id: int,
    from_seq: int,
    to_seq: int,
    exclude_ids: set[int] | None = None,
) -> int | None:
    """Give up the RAC berth ``seat_id`` held by ``passenger_id``.

    Returns the seat id if the berth became completely free, otherwise ``None`` (the passenger
    only shared it, or the partner took it over).
    """
    strategy = STRATEGIES[ctx.strategy]
    rows = strategy.lock_segments(ctx, run_id, [seat_id], from_seq, to_seq)
    owned = [r for r in rows if r.status == SeatStatus.BOOKED and r.passenger_id == passenger_id]
    if not owned:
        return None  # a sharer, not the owner: no inventory to change
    partner = (
        BookingPassenger.objects.filter(
            seat_id=seat_id, current_status="RAC", booking__run_id=run_id
        )
        .exclude(pk__in=(exclude_ids or set()) | {passenger_id})
        .select_related("booking")
        .first()
    )
    if partner is None:
        strategy.apply_update(ctx, owned, SeatStatus.AVAILABLE, passenger_id=None)
        return seat_id
    pf, pt = partner.booking.from_seq, partner.booking.to_seq
    keep = [r for r in owned if pf <= r.segment_no < pt]
    rest = [r for r in owned if not (pf <= r.segment_no < pt)]
    if keep:
        strategy.apply_update(ctx, keep, SeatStatus.BOOKED, passenger_id=partner.passenger_id)
    else:
        BookingPassenger.objects.filter(pk=partner.pk).update(seat_id=None)
    if rest:
        strategy.apply_update(ctx, rest, SeatStatus.AVAILABLE, passenger_id=None)
    return seat_id if rest and not keep else None
