"""Booking models: requests, holds, bookings (PNR), passengers, PNR status view."""

import uuid

from django.db import models
from django.db.models.expressions import RawSQL
from django.db.models.functions import Now

from apps.core.enums import (
    BerthPref,
    BookingStatus,
    Channel,
    Gender,
    HoldStatus,
    PaxStatus,
    RequestStatus,
    RequestType,
)
from apps.core.fields import PgEnumField


class BookingRequest(models.Model):
    """rail.booking_requests: idempotent, FIFO request queue."""

    request_id = models.BigAutoField(primary_key=True)
    request_uuid = models.UUIDField(unique=True, default=uuid.uuid4)
    user = models.ForeignKey(
        "accounts.User", models.DO_NOTHING, db_column="user_id", related_name="+"
    )
    run = models.ForeignKey(
        "inventory.TrainRun", models.DO_NOTHING, db_column="run_id", related_name="+"
    )
    travel_class = models.ForeignKey(
        "catalog.TravelClass", models.DO_NOTHING, db_column="class_code", related_name="+"
    )
    quota = models.ForeignKey(
        "catalog.Quota", models.DO_NOTHING, db_column="quota_code", related_name="+"
    )
    from_seq = models.SmallIntegerField()
    to_seq = models.SmallIntegerField()
    pax_count = models.SmallIntegerField()
    request_type = PgEnumField(
        enum_name="request_type_t",
        choices=RequestType.choices,
        default=RequestType.BOOK,
        db_default=RequestType.BOOK,
    )
    channel = PgEnumField(
        enum_name="channel_t", choices=Channel.choices, default=Channel.WEB, db_default=Channel.WEB
    )
    priority = models.SmallIntegerField(default=0, db_default=0)
    status = PgEnumField(
        enum_name="request_status_t",
        choices=RequestStatus.choices,
        default=RequestStatus.QUEUED,
        db_default=RequestStatus.QUEUED,
    )
    worker_thread = models.CharField(max_length=40, null=True, blank=True)
    retry_count = models.SmallIntegerField(default=0, db_default=0)
    failure_reason = models.CharField(max_length=255, null=True, blank=True)
    enqueued_at = models.DateTimeField(db_default=Now())
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "booking_requests"

    def __str__(self) -> str:
        return f"request {self.request_id} ({self.status})"


class SeatHold(models.Model):
    """rail.seat_holds: temporary reservation with a TTL."""

    hold_id = models.BigAutoField(primary_key=True)
    request = models.ForeignKey(
        BookingRequest, models.DO_NOTHING, db_column="request_id", related_name="holds"
    )
    user = models.ForeignKey(
        "accounts.User", models.DO_NOTHING, db_column="user_id", related_name="+"
    )
    run = models.ForeignKey(
        "inventory.TrainRun", models.DO_NOTHING, db_column="run_id", related_name="+"
    )
    from_seq = models.SmallIntegerField()
    to_seq = models.SmallIntegerField()
    status = PgEnumField(
        enum_name="hold_status_t",
        choices=HoldStatus.choices,
        default=HoldStatus.ACTIVE,
        db_default=HoldStatus.ACTIVE,
    )
    created_at = models.DateTimeField(db_default=Now())
    expires_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "seat_holds"

    def __str__(self) -> str:
        return f"hold {self.hold_id} ({self.status})"


class SeatHoldItem(models.Model):
    """rail.seat_hold_items, PK (hold_id, seat_id)."""

    pk = models.CompositePrimaryKey("hold", "seat")
    hold = models.ForeignKey(SeatHold, models.DO_NOTHING, db_column="hold_id", related_name="items")
    seat = models.ForeignKey(
        "inventory.Seat", models.DO_NOTHING, db_column="seat_id", related_name="+"
    )

    class Meta:
        managed = False
        db_table = "seat_hold_items"

    def __str__(self) -> str:
        return f"hold {self.hold_id} seat {self.seat_id}"


class Booking(models.Model):
    """rail.bookings, keyed by the 10-digit PNR (default from ``pnr_seq``)."""

    pnr = models.CharField(
        max_length=10, primary_key=True, db_default=RawSQL("nextval('pnr_seq')::text", [])
    )
    request = models.OneToOneField(
        BookingRequest, models.DO_NOTHING, db_column="request_id", related_name="booking"
    )
    hold = models.ForeignKey(
        SeatHold, models.DO_NOTHING, db_column="hold_id", null=True, blank=True, related_name="+"
    )
    user = models.ForeignKey(
        "accounts.User", models.DO_NOTHING, db_column="user_id", related_name="bookings"
    )
    run = models.ForeignKey(
        "inventory.TrainRun", models.DO_NOTHING, db_column="run_id", related_name="bookings"
    )
    travel_class = models.ForeignKey(
        "catalog.TravelClass", models.DO_NOTHING, db_column="class_code", related_name="+"
    )
    quota = models.ForeignKey(
        "catalog.Quota", models.DO_NOTHING, db_column="quota_code", related_name="+"
    )
    boarding = models.ForeignKey(
        "catalog.Station", models.DO_NOTHING, db_column="boarding_code", related_name="+"
    )
    from_seq = models.SmallIntegerField()
    to_seq = models.SmallIntegerField()
    pax_count = models.SmallIntegerField()
    booking_status = PgEnumField(enum_name="booking_status_t", choices=BookingStatus.choices)
    total_fare = models.DecimalField(max_digits=10, decimal_places=2)
    channel = PgEnumField(enum_name="channel_t", choices=Channel.choices)
    booked_by = models.ForeignKey(
        "accounts.User",
        models.DO_NOTHING,
        db_column="booked_by",
        null=True,
        blank=True,
        related_name="+",
    )
    booked_at = models.DateTimeField(db_default=Now())
    version = models.IntegerField(default=0, db_default=0)

    class Meta:
        managed = False
        db_table = "bookings"

    def __str__(self) -> str:
        return f"PNR {self.pnr}"


class BookingPassenger(models.Model):
    """rail.booking_passengers."""

    passenger_id = models.BigAutoField(primary_key=True)
    booking = models.ForeignKey(
        Booking, models.DO_NOTHING, db_column="pnr", related_name="passengers"
    )
    pax_seq = models.SmallIntegerField()
    name = models.CharField(max_length=60)
    age = models.SmallIntegerField()
    gender = PgEnumField(enum_name="gender_t", choices=Gender.choices, max_length=1)
    berth_preference = PgEnumField(
        enum_name="berth_pref_t",
        choices=BerthPref.choices,
        default=BerthPref.NONE,
        db_default=BerthPref.NONE,
    )
    concession_code = models.CharField(max_length=10, null=True, blank=True)
    booking_status = PgEnumField(enum_name="pax_status_t", choices=PaxStatus.choices)
    booking_position = models.SmallIntegerField(null=True, blank=True)
    current_status = PgEnumField(enum_name="pax_status_t", choices=PaxStatus.choices)
    current_position = models.SmallIntegerField(null=True, blank=True)
    seat = models.ForeignKey(
        "inventory.Seat",
        models.DO_NOTHING,
        db_column="seat_id",
        null=True,
        blank=True,
        related_name="+",
    )
    fare = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        managed = False
        db_table = "booking_passengers"

    def __str__(self) -> str:
        return f"{self.booking_id}/{self.pax_seq} {self.name}"


class VPnrStatus(models.Model):
    """rail.v_pnr_status (read-only view)."""

    pk = models.CompositePrimaryKey("pnr", "pax_seq")
    pnr = models.CharField(max_length=10)
    run_id = models.BigIntegerField()
    train_no = models.CharField(max_length=5)
    train_name = models.CharField(max_length=100)
    journey_date = models.DateField()
    class_code = models.CharField(max_length=3)
    quota_code = models.CharField(max_length=3)
    pax_seq = models.SmallIntegerField()
    name = models.CharField(max_length=60)
    age = models.SmallIntegerField()
    gender = PgEnumField(enum_name="gender_t", choices=Gender.choices, max_length=1)
    booking_status = models.TextField()
    current_status = models.TextField()

    class Meta:
        managed = False
        db_table = "v_pnr_status"

    def __str__(self) -> str:
        return f"{self.pnr}/{self.pax_seq} {self.current_status}"
