"""Inventory serializers."""

from typing import Any

from rest_framework import serializers

from apps.core.enums import SeatStatus
from apps.inventory.models import TrainRun


class JourneyQuerySerializer(serializers.Serializer[Any]):
    """``from`` / ``to`` / ``class`` query parameters."""

    from_code = serializers.RegexField(r"^[A-Za-z]{1,5}$")
    to_code = serializers.RegexField(r"^[A-Za-z]{1,5}$")
    class_code = serializers.RegexField(r"^[A-Za-z0-9]{1,3}$", required=False, allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Upper-case codes."""
        return {k: (v.upper() if isinstance(v, str) else v) for k, v in attrs.items() if v}


class CoachSerializer(serializers.Serializer[Any]):
    """Coach with free berths for the journey."""

    run_coach_id = serializers.IntegerField()
    coach_label = serializers.CharField()
    class_code = serializers.CharField()
    available_count = serializers.IntegerField()


class BerthSerializer(serializers.Serializer[Any]):
    """One berth in a seat map."""

    seat_id = serializers.IntegerField()
    berth_no = serializers.IntegerField()
    berth_type = serializers.CharField()
    compartment_no = serializers.IntegerField()
    quota_code = serializers.CharField()
    status = serializers.ChoiceField(choices=SeatStatus.choices)
    hold_expires_at = serializers.DateTimeField(allow_null=True)
    is_mine = serializers.BooleanField()


class SeatMapSerializer(serializers.Serializer[Any]):
    """Seat map response."""

    run_id = serializers.IntegerField()
    run_coach_id = serializers.IntegerField()
    coach_label = serializers.CharField()
    class_code = serializers.CharField()
    berths = BerthSerializer(many=True)
    from_seq = serializers.IntegerField()
    to_seq = serializers.IntegerField()

    def to_representation(self, instance: dict[str, Any]) -> dict[str, Any]:
        """Add the reserved-word keys ``from`` and ``to``."""
        data = dict(super().to_representation(instance))
        data["from"], data["to"] = instance["from"], instance["to"]
        return data


class RunAdminSerializer(serializers.ModelSerializer[TrainRun]):
    """Run row for the admin console."""

    train_no = serializers.CharField(source="train_id")
    train_name = serializers.CharField(source="train.train_name")

    class Meta:
        model = TrainRun
        fields = (
            "run_id",
            "train_no",
            "train_name",
            "journey_date",
            "run_status",
            "booking_opens_at",
            "chart_prepared",
        )


class BlockSerializer(serializers.Serializer[Any]):
    """Body for block / unblock."""

    seat_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), min_length=1, max_length=500
    )
    reason = serializers.CharField(max_length=200)
    from_seq = serializers.IntegerField(required=False, min_value=1)
    to_seq = serializers.IntegerField(required=False, min_value=2)
