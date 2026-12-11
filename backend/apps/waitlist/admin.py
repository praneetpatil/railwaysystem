"""Waitlist admin."""

from django.contrib import admin

from apps.core.admin import ReadOnlyAdmin
from apps.waitlist.models import Cancellation, PromotionHistory, WaitlistQueue


@admin.register(WaitlistQueue)
class WaitlistQueueAdmin(ReadOnlyAdmin):
    """RAC / WL queue."""

    list_display = (
        "wq_id",
        "run",
        "class_code",
        "quota_code",
        "queue_type",
        "queue_position",
        "enqueued_at",
    )
    list_filter = ("queue_type", "class_code", "enqueued_at")
    raw_id_fields = ("run", "passenger")


@admin.register(Cancellation)
class CancellationAdmin(ReadOnlyAdmin):
    """Cancellations."""

    list_display = (
        "cancellation_id",
        "booking",
        "passenger",
        "status_before",
        "cancelled_by",
        "cancelled_at",
    )
    list_filter = ("status_before", "cancelled_at")
    search_fields = ("booking__pnr",)
    raw_id_fields = ("booking", "passenger", "cancelled_by", "freed_seat")


@admin.register(PromotionHistory)
class PromotionHistoryAdmin(ReadOnlyAdmin):
    """Promotion history."""

    list_display = (
        "promotion_id",
        "cancellation",
        "passenger",
        "from_status",
        "from_position",
        "to_status",
        "promoted_at",
    )
    list_filter = ("from_status", "to_status", "promoted_at")
    raw_id_fields = ("cancellation", "passenger", "to_seat")
