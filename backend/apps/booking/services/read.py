"""Read-side booking services: summaries, PNR status, list queries."""

from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.accounts.models import User
from apps.booking.models import Booking, BookingPassenger, VPnrStatus
from apps.catalog.models import TrainRoute
from apps.core.exceptions import NotFound


def mask_name(name: str) -> str:
    """First letter followed by ``***`` (``Asha Rao`` -> ``A***``)."""
    return f"{name[:1]}***" if name else "***"


def booking_summary(booking: Booking) -> dict[str, Any]:
    """Everything the detail endpoint and the e-ticket need, with a fixed number of queries."""
    run = booking.run
    train = run.train
    stops = {
        s.stop_seq: s
        for s in TrainRoute.objects.filter(
            train_id=run.train_id,
            stop_seq__in=[booking.from_seq, booking.to_seq],
        ).select_related("station")
    }
    start, end = stops[booking.from_seq], stops[booking.to_seq]
    passengers = []
    for p in (
        BookingPassenger.objects.filter(booking=booking)
        .select_related("seat__run_coach")
        .order_by("pax_seq")
    ):
        status = p.current_status + (f"/{p.current_position}" if p.current_position else "")
        passengers.append(
            {
                "passenger_id": p.passenger_id,
                "pax_seq": p.pax_seq,
                "name": p.name,
                "age": p.age,
                "gender": p.gender,
                "status": status,
                "booking_status": p.booking_status
                + (f"/{p.booking_position}" if p.booking_position else ""),
                "coach": p.seat.run_coach.coach_label if p.seat else None,
                "berth_no": p.seat.berth_no if p.seat else None,
                "berth_type": p.seat.berth_type if p.seat else None,
                "seat_label": p.seat.label if p.seat else None,
                "fare": p.fare,
            }
        )
    return {
        "pnr": booking.pnr,
        "booking_status": booking.booking_status,
        "train_no": train.pk,
        "train_name": train.train_name,
        "train_type": train.train_type,
        "journey_date": run.journey_date,
        "class_code": booking.travel_class_id,
        "quota_code": booking.quota_id,
        "from_station": {
            "code": start.station_id,
            "name": start.station.station_name,
            "departure": start.departure_time,
            "day_offset": start.day_offset,
        },
        "to_station": {
            "code": end.station_id,
            "name": end.station.station_name,
            "arrival": end.arrival_time,
            "day_offset": end.day_offset,
        },
        "distance_km": end.distance_km - start.distance_km,
        "pax_count": booking.pax_count,
        "total_fare": booking.total_fare,
        "channel": booking.channel,
        "booked_at": booking.booked_at,
        "passengers": passengers,
    }


def get_booking_or_404(pnr: str) -> Booking:
    """Booking with run and train loaded, or ``NotFound``."""
    booking = (
        Booking.objects.select_related("run__train", "user").filter(pk=pnr).first()
        if len(pnr) == 10 and pnr.isdigit()
        else None
    )
    if booking is None:
        raise NotFound(f"PNR {pnr} not found.")
    return booking


def user_bookings(user: User, status: str | None, when: str | None) -> QuerySet[Booking]:
    """The user's bookings, newest first, optionally filtered by status and upcoming/past."""
    qs = Booking.objects.filter(user=user).select_related("run__train").order_by("-booked_at")
    if status:
        qs = qs.filter(booking_status=status.upper())
    today = timezone.localdate()
    if when == "upcoming":
        qs = qs.filter(run__journey_date__gte=today)
    elif when == "past":
        qs = qs.filter(run__journey_date__lt=today)
    return qs


def destination_codes(bookings: list[Booking]) -> dict[tuple[str, int], str]:
    """``{(train_no, stop_seq): station_code}`` for the destination of each booking."""
    if not bookings:
        return {}
    cond = Q()
    for b in bookings:
        cond |= Q(train_id=b.run.train_id, stop_seq=b.to_seq)
    return {
        (t, seq): code
        for t, seq, code in TrainRoute.objects.filter(cond).values_list(
            "train_id", "stop_seq", "station_id"
        )
    }


def pnr_status(pnr: str, *, full_names: bool) -> list[dict[str, Any]]:
    """Rows of ``v_pnr_status``; names are masked unless ``full_names``.

    Raises:
        NotFound: unknown PNR.
    """
    if not (len(pnr) == 10 and pnr.isdigit()):
        raise NotFound(f"PNR {pnr} not found.")
    rows = list(VPnrStatus.objects.filter(pnr=pnr).order_by("pax_seq"))
    if not rows:
        raise NotFound(f"PNR {pnr} not found.")
    return [
        {
            "pnr": r.pnr,
            "train_no": r.train_no,
            "train_name": r.train_name,
            "journey_date": r.journey_date,
            "class_code": r.class_code,
            "quota_code": r.quota_code,
            "pax_seq": r.pax_seq,
            "name": r.name if full_names else mask_name(r.name),
            "age": r.age,
            "gender": r.gender,
            "booking_status": r.booking_status,
            "current_status": r.current_status,
        }
        for r in rows
    ]


def passenger_statuses(bookings: list[Booking]) -> dict[str, list[dict[str, str]]]:
    """``{pnr: [{name, status}]}`` for a page of bookings, in one query."""
    out: dict[str, list[dict[str, str]]] = {b.pnr: [] for b in bookings}
    rows = (
        BookingPassenger.objects.filter(booking__in=bookings)
        .order_by("booking_id", "pax_seq")
        .values_list("booking_id", "name", "current_status", "current_position")
    )
    for pnr, name, status, position in rows:
        out.setdefault(pnr, []).append(
            {"name": name, "status": status + (f"/{position}" if position else "")}
        )
    return out
