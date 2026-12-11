"""Inventory admin (seat-segment inventory is strictly read-only)."""

from django.contrib import admin

from apps.core.admin import ReadOnlyAdmin
from apps.core.admin_tables import register_table
from apps.inventory.models import (
    ClassAvailability,
    RouteSegment,
    RunCoach,
    Seat,
    SeatSegmentInventory,
    TrainRun,
    VSeatAvailability,
)


@admin.register(TrainRun)
class TrainRunAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Runs."""

    list_display = (
        "run_id",
        "train",
        "journey_date",
        "run_status",
        "booking_opens_at",
        "chart_prepared",
    )
    list_filter = ("run_status", "journey_date", "chart_prepared")
    search_fields = ("train__train_no", "train__train_name")
    raw_id_fields = ("train",)


@admin.register(RunCoach)
class RunCoachAdmin(ReadOnlyAdmin):
    """Run coaches."""

    list_display = ("run_coach_id", "run", "coach_label", "coach_type")
    search_fields = ("run__train__train_no", "coach_label")
    raw_id_fields = ("run",)


@admin.register(Seat)
class SeatAdmin(ReadOnlyAdmin):
    """Seats."""

    list_display = ("seat_id", "run_coach", "berth_no", "berth_type", "compartment_no", "quota")
    list_filter = ("berth_type", "quota")
    raw_id_fields = ("run_coach",)


register_table(
    RouteSegment,
    list_display=("run", "segment_no", "from_station", "to_station"),
    search_fields=(),
    list_filter=(),
)


register_table(
    SeatSegmentInventory,
    list_display=(
        "seat",
        "segment_no",
        "run_id",
        "class_code",
        "quota_code",
        "status",
        "version",
        "updated_at",
    ),
    search_fields=("run_id",),
    list_filter=("status", "class_code", "quota_code"),
)


register_table(
    ClassAvailability,
    list_display=(
        "run",
        "travel_class",
        "quota",
        "total_seats",
        "rac_capacity",
        "wl_limit",
        "version",
    ),
    search_fields=(),
    list_filter=("travel_class", "quota"),
)


register_table(
    VSeatAvailability,
    list_display=(
        "run_id",
        "class_code",
        "quota_code",
        "segment_no",
        "available",
        "held",
        "booked",
        "blocked",
        "capacity",
    ),
    search_fields=(),
    list_filter=("class_code", "quota_code"),
)
