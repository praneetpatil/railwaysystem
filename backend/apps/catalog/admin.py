"""Catalogue admin."""

from django.contrib import admin

from apps.catalog.models import (
    BerthLayout,
    CoachType,
    FareRule,
    Quota,
    Station,
    Train,
    TrainCoachComposition,
    TrainRoute,
    TrainRunningDay,
    TravelClass,
)
from apps.core.admin import ReadOnlyAdmin
from apps.core.admin_tables import register_table


@admin.register(Station)
class StationAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Stations."""

    list_display = ("station_code", "station_name", "city", "state", "zone_code")
    list_filter = ("state", "zone_code")
    search_fields = ("station_code", "station_name", "city")


@admin.register(Train)
class TrainAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Trains."""

    list_display = ("train_no", "train_name", "train_type", "source", "dest", "is_active")
    list_filter = ("train_type", "is_active")
    search_fields = ("train_no", "train_name")
    raw_id_fields = ("source", "dest")


@admin.register(TravelClass)
class TravelClassAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Travel classes."""

    list_display = ("class_code", "class_name", "rac_allowed", "rac_per_coach")
    list_filter = ("rac_allowed",)
    search_fields = ("class_code", "class_name")


@admin.register(Quota)
class QuotaAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Quotas."""

    list_display = ("quota_code", "quota_name", "opens_days_before", "opens_at_time", "refundable")
    list_filter = ("refundable",)
    search_fields = ("quota_code", "quota_name")


@admin.register(CoachType)
class CoachTypeAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Coach types."""

    list_display = ("coach_type_id", "travel_class", "coach_prefix", "total_berths")
    list_filter = ("travel_class",)


@admin.register(FareRule)
class FareRuleAdmin(ReadOnlyAdmin):
    """Fare rules (read-only; the DB forbids overlapping validity)."""

    list_display = (
        "fare_rule_id",
        "train_type",
        "travel_class",
        "quota",
        "base_per_km",
        "reservation_fee",
        "superfast_charge",
        "gst_pct",
        "valid_during",
    )
    list_filter = ("train_type", "travel_class", "quota")


register_table(
    TrainRoute,
    list_display=("train", "stop_seq", "station", "arrival_time", "departure_time", "distance_km"),
    search_fields=("train__train_no", "station__station_code"),
    list_filter=("station",),
)


register_table(
    TrainRunningDay,
    list_display=("train", "weekday"),
    search_fields=("train__train_no",),
    list_filter=("weekday",),
)


register_table(
    BerthLayout,
    list_display=("coach_type", "berth_no", "berth_type", "compartment_no", "is_rac_berth"),
    search_fields=(),
    list_filter=("berth_type", "is_rac_berth", "coach_type"),
)


register_table(
    TrainCoachComposition,
    list_display=("train", "coach_label", "coach_type", "position_no"),
    search_fields=("train__train_no", "coach_label"),
    list_filter=(),
)
