"""Run-time inventory models (per journey date). All unmanaged: DDL lives in rail schema."""

from django.db import models
from django.db.models.functions import Now

from apps.core.enums import Berth, RunStatus, SeatStatus
from apps.core.exceptions import ValidationFailed
from apps.core.fields import PgEnumField


class TrainRun(models.Model):
    """rail.train_runs: one scheduled journey of a train on a date."""

    run_id = models.BigAutoField(primary_key=True)
    train = models.ForeignKey(
        "catalog.Train", models.DO_NOTHING, db_column="train_no", related_name="runs"
    )
    journey_date = models.DateField()
    booking_opens_at = models.DateTimeField()
    chart_prepared = models.BooleanField(default=False, db_default=False)
    chart_prepared_at = models.DateTimeField(null=True, blank=True)
    run_status = PgEnumField(
        enum_name="run_status_t",
        choices=RunStatus.choices,
        default=RunStatus.SCHEDULED,
        db_default=RunStatus.SCHEDULED,
    )

    class Meta:
        managed = False
        db_table = "train_runs"

    def __str__(self) -> str:
        return f"{self.train_id} on {self.journey_date}"

    def segment_range(self, from_station: str, to_station: str) -> tuple[int, int]:
        """Return ``(from_seq, to_seq)`` for a journey between two station codes.

        A journey from stop F to stop T uses segment numbers F..T-1.

        Raises:
            ValidationFailed: if the train does not stop at either station or the
                stations are not in travelling order.
        """
        from apps.catalog.models import TrainRoute

        seqs = dict(
            TrainRoute.objects.filter(
                train_id=self.train_id, station_id__in=[from_station, to_station]
            ).values_list("station_id", "stop_seq")
        )
        for code in (from_station, to_station):
            if code not in seqs:
                raise ValidationFailed(
                    f"Train {self.train_id} does not stop at {code}.",
                    code="STATION_NOT_ON_ROUTE",
                    details={"station": code, "train_no": self.train_id},
                )
        from_seq, to_seq = seqs[from_station], seqs[to_station]
        if from_seq >= to_seq:
            raise ValidationFailed(
                "Destination must come after the boarding station on this train's route.",
                code="INVALID_STATION_ORDER",
                details={"from": from_station, "to": to_station},
            )
        return from_seq, to_seq


class RouteSegment(models.Model):
    """rail.route_segments, PK (run_id, segment_no); segment_no equals the from stop_seq."""

    pk = models.CompositePrimaryKey("run", "segment_no")
    run = models.ForeignKey(
        TrainRun, models.DO_NOTHING, db_column="run_id", related_name="segments"
    )
    segment_no = models.SmallIntegerField()
    from_station = models.ForeignKey(
        "catalog.Station", models.DO_NOTHING, db_column="from_station", related_name="+"
    )
    to_station = models.ForeignKey(
        "catalog.Station", models.DO_NOTHING, db_column="to_station", related_name="+"
    )

    class Meta:
        managed = False
        db_table = "route_segments"

    def __str__(self) -> str:
        return (
            f"run {self.run_id} seg {self.segment_no}: {self.from_station_id}>{self.to_station_id}"
        )


class RunCoach(models.Model):
    """rail.run_coaches: a coach of a particular run."""

    run_coach_id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(TrainRun, models.DO_NOTHING, db_column="run_id", related_name="coaches")
    coach_label = models.CharField(max_length=4)
    coach_type = models.ForeignKey(
        "catalog.CoachType", models.DO_NOTHING, db_column="coach_type_id", related_name="+"
    )

    class Meta:
        managed = False
        db_table = "run_coaches"

    def __str__(self) -> str:
        return f"run {self.run_id} {self.coach_label}"


class Seat(models.Model):
    """rail.seats: one physical berth of a run coach."""

    seat_id = models.BigAutoField(primary_key=True)
    run_coach = models.ForeignKey(
        RunCoach, models.DO_NOTHING, db_column="run_coach_id", related_name="seats"
    )
    berth_no = models.SmallIntegerField()
    berth_type = PgEnumField(enum_name="berth_t", choices=Berth.choices)
    compartment_no = models.SmallIntegerField()
    quota = models.ForeignKey(
        "catalog.Quota",
        models.DO_NOTHING,
        db_column="quota_code",
        related_name="+",
        default="GN",
        db_default="GN",
    )

    class Meta:
        managed = False
        db_table = "seats"

    def __str__(self) -> str:
        return self.label

    @property
    def label(self) -> str:
        """Human label ``coach/berth_no/berth_type`` such as ``S1/23/LB``."""
        return f"{self.run_coach.coach_label}/{self.berth_no}/{self.berth_type}"


class SeatSegmentInventory(models.Model):
    """rail.seat_segment_inventory: THE concurrency table, one row per (seat, segment).

    Every change must lock the row (SELECT ... FOR UPDATE) or check ``version``,
    and run inside ``concurrency.run_txn`` so it is logged.
    """

    pk = models.CompositePrimaryKey("seat", "segment_no")
    seat = models.ForeignKey(Seat, models.DO_NOTHING, db_column="seat_id", related_name="inventory")
    segment_no = models.SmallIntegerField()
    run_id = models.BigIntegerField()
    class_code = models.CharField(max_length=3)
    quota_code = models.CharField(max_length=3)
    status = PgEnumField(
        enum_name="seat_status_t",
        choices=SeatStatus.choices,
        default=SeatStatus.AVAILABLE,
        db_default=SeatStatus.AVAILABLE,
    )
    hold = models.ForeignKey(
        "booking.SeatHold",
        models.DO_NOTHING,
        db_column="hold_id",
        null=True,
        blank=True,
        related_name="+",
    )
    passenger = models.ForeignKey(
        "booking.BookingPassenger",
        models.DO_NOTHING,
        db_column="passenger_id",
        null=True,
        blank=True,
        related_name="+",
    )
    version = models.IntegerField(default=0, db_default=0)
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "seat_segment_inventory"

    def __str__(self) -> str:
        return f"seat {self.seat_id} seg {self.segment_no} {self.status}"


class ClassAvailability(models.Model):
    """rail.class_availability, PK (run_id, class_code, quota_code)."""

    pk = models.CompositePrimaryKey("run", "travel_class", "quota")
    run = models.ForeignKey(
        TrainRun, models.DO_NOTHING, db_column="run_id", related_name="availability"
    )
    travel_class = models.ForeignKey(
        "catalog.TravelClass", models.DO_NOTHING, db_column="class_code", related_name="+"
    )
    quota = models.ForeignKey(
        "catalog.Quota", models.DO_NOTHING, db_column="quota_code", related_name="+"
    )
    total_seats = models.SmallIntegerField()
    rac_capacity = models.SmallIntegerField(default=0, db_default=0)
    wl_limit = models.SmallIntegerField(default=400, db_default=400)
    next_rac_no = models.SmallIntegerField(default=1, db_default=1)
    next_wl_no = models.SmallIntegerField(default=1, db_default=1)
    version = models.IntegerField(default=0, db_default=0)

    class Meta:
        managed = False
        db_table = "class_availability"

    def __str__(self) -> str:
        return f"run {self.run_id} {self.travel_class_id}/{self.quota_id}"


class VSeatAvailability(models.Model):
    """rail.v_seat_availability (read-only view)."""

    pk = models.CompositePrimaryKey("run_id", "class_code", "quota_code", "segment_no")
    run_id = models.BigIntegerField()
    class_code = models.CharField(max_length=3)
    quota_code = models.CharField(max_length=3)
    segment_no = models.SmallIntegerField()
    available = models.BigIntegerField()
    held = models.BigIntegerField()
    booked = models.BigIntegerField()
    blocked = models.BigIntegerField()
    capacity = models.BigIntegerField()

    class Meta:
        managed = False
        db_table = "v_seat_availability"

    def __str__(self) -> str:
        return f"run {self.run_id} {self.class_code}/{self.quota_code} seg {self.segment_no}"
