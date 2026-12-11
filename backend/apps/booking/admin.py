"""Booking admin."""

from django.contrib import admin

from apps.booking.models import (
    Booking,
    BookingPassenger,
    BookingRequest,
    SeatHold,
    SeatHoldItem,
    VPnrStatus,
)
from apps.core.admin import ReadOnlyAdmin
from apps.core.admin_tables import register_table


@admin.register(BookingRequest)
class BookingRequestAdmin(ReadOnlyAdmin):
    """Booking requests."""

    list_display = (
        "request_id",
        "request_uuid",
        "user",
        "run",
        "status",
        "request_type",
        "channel",
        "enqueued_at",
    )
    list_filter = ("status", "request_type", "channel", "enqueued_at")
    search_fields = ("request_uuid", "user__email")
    raw_id_fields = ("user", "run")


@admin.register(SeatHold)
class SeatHoldAdmin(ReadOnlyAdmin):
    """Seat holds."""

    list_display = ("hold_id", "request", "user", "run", "status", "created_at", "expires_at")
    list_filter = ("status", "created_at")
    search_fields = ("user__email",)
    raw_id_fields = ("request", "user", "run")


register_table(SeatHoldItem, list_display=("hold", "seat"), search_fields=(), list_filter=())


@admin.register(Booking)
class BookingAdmin(ReadOnlyAdmin):
    """Bookings (search by PNR)."""

    list_display = (
        "pnr",
        "user",
        "run",
        "travel_class",
        "quota",
        "booking_status",
        "pax_count",
        "total_fare",
        "booked_at",
    )
    list_filter = ("booking_status", "channel", "travel_class", "booked_at")
    search_fields = ("pnr", "user__email")
    raw_id_fields = ("request", "hold", "user", "run", "booked_by")


@admin.register(BookingPassenger)
class BookingPassengerAdmin(ReadOnlyAdmin):
    """Booking passengers."""

    list_display = ("passenger_id", "booking", "pax_seq", "name", "current_status", "seat", "fare")
    list_filter = ("current_status", "booking_status", "gender")
    search_fields = ("booking__pnr", "name")
    raw_id_fields = ("booking", "seat")


register_table(
    VPnrStatus,
    list_display=(
        "pnr",
        "train_no",
        "journey_date",
        "pax_seq",
        "name",
        "booking_status",
        "current_status",
    ),
    search_fields=("pnr", "train_no"),
    list_filter=("journey_date", "class_code"),
)
