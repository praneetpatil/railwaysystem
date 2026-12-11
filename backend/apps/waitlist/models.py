"""Waitlist / RAC queue, cancellations and promotion history."""

from django.db import models
from django.db.models.functions import Now

from apps.core.enums import PaxStatus, QueueType
from apps.core.fields import PgEnumField


class WaitlistQueue(models.Model):
    """rail.waitlist_queue: one row per RAC/WL passenger."""

    wq_id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(
        "inventory.TrainRun", models.DO_NOTHING, db_column="run_id", related_name="+"
    )
    class_code = models.CharField(max_length=3)
    quota_code = models.CharField(max_length=3)
    queue_type = PgEnumField(enum_name="queue_type_t", choices=QueueType.choices)
    queue_position = models.SmallIntegerField()
    passenger = models.OneToOneField(
        "booking.BookingPassenger",
        models.DO_NOTHING,
        db_column="passenger_id",
        related_name="queue_entry",
    )
    from_seq = models.SmallIntegerField()
    to_seq = models.SmallIntegerField()
    enqueued_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "waitlist_queue"

    def __str__(self) -> str:
        return f"{self.queue_type}/{self.queue_position} run {self.run_id}"


class Cancellation(models.Model):
    """rail.cancellations."""

    cancellation_id = models.BigAutoField(primary_key=True)
    booking = models.ForeignKey(
        "booking.Booking", models.DO_NOTHING, db_column="pnr", related_name="cancellations"
    )
    passenger = models.OneToOneField(
        "booking.BookingPassenger",
        models.DO_NOTHING,
        db_column="passenger_id",
        related_name="cancellation",
    )
    cancelled_by = models.ForeignKey(
        "accounts.User", models.DO_NOTHING, db_column="cancelled_by", related_name="+"
    )
    reason = models.CharField(max_length=255, null=True, blank=True)
    status_before = PgEnumField(enum_name="pax_status_t", choices=PaxStatus.choices)
    freed_seat = models.ForeignKey(
        "inventory.Seat",
        models.DO_NOTHING,
        db_column="freed_seat_id",
        null=True,
        blank=True,
        related_name="+",
    )
    cancelled_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "cancellations"

    def __str__(self) -> str:
        return f"cancellation {self.cancellation_id} ({self.booking_id})"


class PromotionHistory(models.Model):
    """rail.promotion_history."""

    promotion_id = models.BigAutoField(primary_key=True)
    cancellation = models.ForeignKey(
        Cancellation, models.DO_NOTHING, db_column="cancellation_id", related_name="promotions"
    )
    passenger = models.ForeignKey(
        "booking.BookingPassenger",
        models.DO_NOTHING,
        db_column="passenger_id",
        related_name="promotions",
    )
    from_status = PgEnumField(enum_name="queue_type_t", choices=QueueType.choices)
    from_position = models.SmallIntegerField()
    to_status = PgEnumField(enum_name="pax_status_t", choices=PaxStatus.choices)
    to_seat = models.ForeignKey(
        "inventory.Seat",
        models.DO_NOTHING,
        db_column="to_seat_id",
        null=True,
        blank=True,
        related_name="+",
    )
    promoted_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "promotion_history"

    def __str__(self) -> str:
        return f"promotion {self.promotion_id} -> {self.to_status}"
