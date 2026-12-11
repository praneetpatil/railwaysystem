"""Booking-level status derived from its passengers."""

from django.db.models import F

from apps.booking.models import Booking, BookingPassenger
from apps.core.enums import BookingStatus


def derive_status(passenger_statuses: list[str]) -> str:
    """Booking status for passengers' current statuses.

    Precedence: no active passenger -> CANCELLED; any WL -> WAITLISTED; any RAC -> RAC;
    some cancelled but others confirmed -> PARTIALLY_CANCELLED; otherwise CONFIRMED.
    """
    active = [s for s in passenger_statuses if s != "CAN"]
    if not active:
        return BookingStatus.CANCELLED.value
    if "WL" in active:
        return BookingStatus.WAITLISTED.value
    if "RAC" in active:
        return BookingStatus.RAC.value
    if len(active) < len(passenger_statuses):
        return BookingStatus.PARTIALLY_CANCELLED.value
    return BookingStatus.CONFIRMED.value


def recompute_booking_status(pnr: str, *, all_cancelled_as: str | None = None) -> str:
    """Recompute and store ``bookings.booking_status`` (bumping ``version``); return it.

    ``all_cancelled_as`` replaces CANCELLED when nobody is active (CHART_DROPPED at charting).
    """
    statuses = list(
        BookingPassenger.objects.filter(booking_id=pnr).values_list("current_status", flat=True)
    )
    new = derive_status([str(s) for s in statuses])
    if new == BookingStatus.CANCELLED and all_cancelled_as:
        new = all_cancelled_as
    Booking.objects.filter(pk=pnr).update(booking_status=new, version=F("version") + 1)
    return new
