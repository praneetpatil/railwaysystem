"""Catalogue serializers: query-parameter validation and response shapes."""

from typing import Any

from rest_framework import serializers

from apps.catalog.models import Station, Train, TrainRoute


class StationSerializer(serializers.ModelSerializer[Station]):
    """Autocomplete item."""

    code = serializers.CharField(source="station_code")
    name = serializers.CharField(source="station_name")

    class Meta:
        model = Station
        fields = ("code", "name", "city", "state")


class JourneyParamsSerializer(serializers.Serializer[Any]):
    """Query params shared by search/availability/fare (``from``/``to``/``class``/``quota``)."""

    from_code = serializers.RegexField(r"^[A-Za-z]{1,5}$", required=False)
    to_code = serializers.RegexField(r"^[A-Za-z]{1,5}$", required=False)
    date = serializers.DateField(required=False)
    class_code = serializers.RegexField(r"^[A-Za-z0-9]{1,3}$", required=False)
    quota_code = serializers.RegexField(r"^[A-Za-z]{1,3}$", required=False)
    run_id = serializers.IntegerField(required=False, min_value=1)
    age = serializers.IntegerField(required=False, min_value=0, max_value=125)


class StopSerializer(serializers.ModelSerializer[TrainRoute]):
    """One stop of a train's route."""

    station_code = serializers.CharField(source="station_id")
    station_name = serializers.CharField(source="station.station_name")

    class Meta:
        model = TrainRoute
        fields = (
            "stop_seq",
            "station_code",
            "station_name",
            "arrival_time",
            "departure_time",
            "day_offset",
            "distance_km",
            "platform_no",
        )


class TrainDetailSerializer(serializers.ModelSerializer[Train]):
    """Train with its full route and running days."""

    route = StopSerializer(source="stops", many=True)
    source_code = serializers.CharField(source="source_id")
    dest_code = serializers.CharField(source="dest_id")
    running_days = serializers.SerializerMethodField()

    class Meta:
        model = Train
        fields = (
            "train_no",
            "train_name",
            "train_type",
            "source_code",
            "dest_code",
            "is_active",
            "running_days",
            "route",
        )

    def get_running_days(self, obj: Train) -> list[int]:
        """ISO weekdays (1=Mon..7=Sun) the train runs."""
        from apps.catalog.models import TrainRunningDay

        return sorted(TrainRunningDay.objects.filter(train=obj).values_list("weekday", flat=True))


class AvailabilitySerializer(serializers.Serializer[Any]):
    """Availability answer."""

    status = serializers.ChoiceField(choices=["AVAILABLE", "RAC", "WL", "REGRET"])
    available = serializers.IntegerField()
    rac = serializers.IntegerField()
    wl = serializers.IntegerField()


class ClassOptionSerializer(serializers.Serializer[Any]):
    """One class chip in search results."""

    class_code = serializers.CharField()
    fare = serializers.DecimalField(max_digits=10, decimal_places=2, allow_null=True)
    availability = AvailabilitySerializer()


class StopRefFromSerializer(serializers.Serializer[Any]):
    """Boarding stop."""

    code = serializers.CharField()
    seq = serializers.IntegerField()
    departure = serializers.TimeField()
    day_offset = serializers.IntegerField()


class StopRefToSerializer(serializers.Serializer[Any]):
    """Destination stop."""

    code = serializers.CharField()
    seq = serializers.IntegerField()
    arrival = serializers.TimeField()
    day_offset = serializers.IntegerField()


class SearchResultSerializer(serializers.Serializer[Any]):
    """One train in search results."""

    run_id = serializers.IntegerField()
    train_no = serializers.CharField()
    train_name = serializers.CharField()
    train_type = serializers.CharField()
    journey_date = serializers.DateField()
    duration_minutes = serializers.IntegerField()
    distance_km = serializers.IntegerField()
    running_days = serializers.ListField(child=serializers.IntegerField())
    classes = ClassOptionSerializer(many=True)

    def to_representation(self, instance: dict[str, Any]) -> dict[str, Any]:
        """Add the reserved-word keys ``from`` and ``to``."""
        data = dict(super().to_representation(instance))
        data["from"] = StopRefFromSerializer(instance["from"]).data
        data["to"] = StopRefToSerializer(instance["to"]).data
        return data


class FareSerializer(serializers.Serializer[Any]):
    """Fare breakup for one passenger."""

    distance_km = serializers.IntegerField()
    base = serializers.DecimalField(max_digits=10, decimal_places=2)
    reservation_fee = serializers.DecimalField(max_digits=10, decimal_places=2)
    superfast_charge = serializers.DecimalField(max_digits=10, decimal_places=2)
    tatkal_charge = serializers.DecimalField(max_digits=10, decimal_places=2)
    gst = serializers.DecimalField(max_digits=10, decimal_places=2)
    total = serializers.DecimalField(max_digits=10, decimal_places=2)
