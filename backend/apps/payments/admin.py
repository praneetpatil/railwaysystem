"""Payments admin."""

from django.contrib import admin

from apps.core.admin import ReadOnlyAdmin
from apps.payments.models import Payment, Refund


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    """Payments."""

    list_display = ("payment_id", "hold", "booking", "amount", "method", "status", "initiated_at")
    list_filter = ("status", "method", "initiated_at")
    search_fields = ("booking__pnr", "gateway_txn_ref", "gateway_order_id")
    raw_id_fields = ("hold", "booking")


@admin.register(Refund)
class RefundAdmin(ReadOnlyAdmin):
    """Refunds."""

    list_display = (
        "refund_id",
        "cancellation",
        "payment",
        "refund_amount",
        "status",
        "processed_at",
    )
    list_filter = ("status",)
    raw_id_fields = ("cancellation", "payment")
