"""Payments and refunds."""

from django.db import models
from django.db.models.functions import Now

from apps.core.enums import PayMethod, PayStatus, RefundStatus
from apps.core.fields import PgEnumField


class Payment(models.Model):
    """rail.payments (``gateway_order_id`` added by core migration 0003)."""

    payment_id = models.BigAutoField(primary_key=True)
    hold = models.ForeignKey(
        "booking.SeatHold", models.DO_NOTHING, db_column="hold_id", related_name="payments"
    )
    booking = models.ForeignKey(
        "booking.Booking",
        models.DO_NOTHING,
        db_column="pnr",
        null=True,
        blank=True,
        related_name="payments",
    )
    gateway_txn_ref = models.CharField(max_length=64, unique=True, null=True, blank=True)
    gateway_order_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = PgEnumField(enum_name="pay_method_t", choices=PayMethod.choices)
    status = PgEnumField(
        enum_name="pay_status_t",
        choices=PayStatus.choices,
        default=PayStatus.INITIATED,
        db_default=PayStatus.INITIATED,
    )
    simulated_delay_ms = models.IntegerField(null=True, blank=True)
    initiated_at = models.DateTimeField(db_default=Now())
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "payments"

    def __str__(self) -> str:
        return f"payment {self.payment_id} {self.amount} {self.status}"


class Refund(models.Model):
    """rail.refunds."""

    refund_id = models.BigAutoField(primary_key=True)
    cancellation = models.ForeignKey(
        "waitlist.Cancellation",
        models.DO_NOTHING,
        db_column="cancellation_id",
        null=True,
        blank=True,
        related_name="refunds",
    )
    payment = models.ForeignKey(
        Payment, models.DO_NOTHING, db_column="payment_id", related_name="refunds"
    )
    cancellation_charge = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, db_default=0
    )
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = PgEnumField(
        enum_name="refund_status_t",
        choices=RefundStatus.choices,
        default=RefundStatus.PENDING,
        db_default=RefundStatus.PENDING,
    )
    processed_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=40, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "refunds"

    def __str__(self) -> str:
        return f"refund {self.refund_id} {self.refund_amount} {self.status}"
