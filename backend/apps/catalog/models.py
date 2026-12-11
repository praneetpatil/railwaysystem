"""Catalogue models (stations, trains, routes, classes, quotas, coaches, fares)."""

from django.contrib.postgres.fields import DateRangeField
from django.db import models

from apps.core.enums import Berth, TrainType
from apps.core.fields import PgEnumField


class Station(models.Model):
    """rail.stations."""

    station_code = models.CharField(max_length=5, primary_key=True)
    station_name = models.CharField(max_length=100)
    city = models.CharField(max_length=60)
    state = models.CharField(max_length=60)
    zone_code = models.CharField(max_length=5)

    class Meta:
        managed = False
        db_table = "stations"

    def __str__(self) -> str:
        return f"{self.station_code} - {self.station_name}"


class Train(models.Model):
    """rail.trains."""

    train_no = models.CharField(max_length=5, primary_key=True)
    train_name = models.CharField(max_length=100)
    train_type = PgEnumField(enum_name="train_type_t", choices=TrainType.choices)
    source = models.ForeignKey(
        Station, models.DO_NOTHING, db_column="source_code", related_name="+"
    )
    dest = models.ForeignKey(Station, models.DO_NOTHING, db_column="dest_code", related_name="+")
    is_active = models.BooleanField(default=True, db_default=True)

    class Meta:
        managed = False
        db_table = "trains"

    def __str__(self) -> str:
        return f"{self.train_no} {self.train_name}"


class TrainRoute(models.Model):
    """rail.train_routes, PK (train_no, stop_seq)."""

    pk = models.CompositePrimaryKey("train", "stop_seq")
    train = models.ForeignKey(Train, models.DO_NOTHING, db_column="train_no", related_name="stops")
    stop_seq = models.SmallIntegerField()
    station = models.ForeignKey(
        Station, models.DO_NOTHING, db_column="station_code", related_name="+"
    )
    arrival_time = models.TimeField(null=True, blank=True)
    departure_time = models.TimeField(null=True, blank=True)
    day_offset = models.SmallIntegerField(default=0, db_default=0)
    distance_km = models.SmallIntegerField()
    platform_no = models.CharField(max_length=5, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "train_routes"

    def __str__(self) -> str:
        return f"{self.train_id}#{self.stop_seq} {self.station_id}"


class TrainRunningDay(models.Model):
    """rail.train_running_days, PK (train_no, weekday) with ISO weekday 1..7."""

    pk = models.CompositePrimaryKey("train", "weekday")
    train = models.ForeignKey(Train, models.DO_NOTHING, db_column="train_no", related_name="+")
    weekday = models.SmallIntegerField()

    class Meta:
        managed = False
        db_table = "train_running_days"

    def __str__(self) -> str:
        return f"{self.train_id} day {self.weekday}"


class TravelClass(models.Model):
    """rail.travel_classes."""

    class_code = models.CharField(max_length=3, primary_key=True)
    class_name = models.CharField(max_length=40)
    rac_allowed = models.BooleanField(default=False, db_default=False)
    rac_per_coach = models.SmallIntegerField(default=0, db_default=0)

    class Meta:
        managed = False
        db_table = "travel_classes"

    def __str__(self) -> str:
        return str(self.class_code)


class Quota(models.Model):
    """rail.quotas."""

    quota_code = models.CharField(max_length=3, primary_key=True)
    quota_name = models.CharField(max_length=40)
    opens_days_before = models.SmallIntegerField()
    opens_at_time = models.TimeField(null=True, blank=True)
    refundable = models.BooleanField(default=True, db_default=True)

    class Meta:
        managed = False
        db_table = "quotas"

    def __str__(self) -> str:
        return str(self.quota_code)


class CoachType(models.Model):
    """rail.coach_types."""

    coach_type_id = models.SmallAutoField(primary_key=True)
    travel_class = models.ForeignKey(
        TravelClass, models.DO_NOTHING, db_column="class_code", related_name="coach_types"
    )
    coach_prefix = models.CharField(max_length=3)
    total_berths = models.SmallIntegerField()

    class Meta:
        managed = False
        db_table = "coach_types"

    def __str__(self) -> str:
        return f"{self.coach_prefix} ({self.travel_class_id}, {self.total_berths})"


class BerthLayout(models.Model):
    """rail.berth_layouts, PK (coach_type_id, berth_no)."""

    pk = models.CompositePrimaryKey("coach_type", "berth_no")
    coach_type = models.ForeignKey(
        CoachType, models.DO_NOTHING, db_column="coach_type_id", related_name="layout"
    )
    berth_no = models.SmallIntegerField()
    berth_type = PgEnumField(enum_name="berth_t", choices=Berth.choices)
    compartment_no = models.SmallIntegerField()
    is_rac_berth = models.BooleanField(default=False, db_default=False)

    class Meta:
        managed = False
        db_table = "berth_layouts"

    def __str__(self) -> str:
        return f"{self.coach_type_id}/{self.berth_no}/{self.berth_type}"


class TrainCoachComposition(models.Model):
    """rail.train_coach_composition, PK (train_no, coach_label)."""

    pk = models.CompositePrimaryKey("train", "coach_label")
    train = models.ForeignKey(Train, models.DO_NOTHING, db_column="train_no", related_name="+")
    coach_label = models.CharField(max_length=4)
    coach_type = models.ForeignKey(
        CoachType, models.DO_NOTHING, db_column="coach_type_id", related_name="+"
    )
    position_no = models.SmallIntegerField()

    class Meta:
        managed = False
        db_table = "train_coach_composition"

    def __str__(self) -> str:
        return f"{self.train_id} {self.coach_label}"


class FareRule(models.Model):
    """rail.fare_rules (no two rules overlap in time per type/class/quota)."""

    fare_rule_id = models.AutoField(primary_key=True)
    train_type = PgEnumField(enum_name="train_type_t", choices=TrainType.choices)
    travel_class = models.ForeignKey(
        TravelClass, models.DO_NOTHING, db_column="class_code", related_name="+"
    )
    quota = models.ForeignKey(
        Quota, models.DO_NOTHING, db_column="quota_code", related_name="+", db_default="GN"
    )
    base_per_km = models.DecimalField(max_digits=8, decimal_places=4)
    min_distance_km = models.SmallIntegerField(default=0, db_default=0)
    reservation_fee = models.DecimalField(max_digits=8, decimal_places=2, default=0, db_default=0)
    superfast_charge = models.DecimalField(max_digits=8, decimal_places=2, default=0, db_default=0)
    tatkal_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0, db_default=0)
    tatkal_min = models.DecimalField(max_digits=8, decimal_places=2, default=0, db_default=0)
    tatkal_max = models.DecimalField(max_digits=8, decimal_places=2, default=0, db_default=0)
    gst_pct = models.DecimalField(max_digits=5, decimal_places=2, default=5, db_default=5)
    valid_during = DateRangeField()

    class Meta:
        managed = False
        db_table = "fare_rules"

    def __str__(self) -> str:
        return f"{self.train_type}/{self.travel_class_id}/{self.quota_id}"
