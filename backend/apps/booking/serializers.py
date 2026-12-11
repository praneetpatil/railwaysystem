"""Booking serializers (holds)."""

from typing import Any

from rest_framework import serializers

from apps.core.enums import BerthPref, Gender


class HoldPassengerSerializer(serializers.Serializer[Any]):
    """One passenger of a hold. Ages below 5 are rejected (the schema requires 5-125)."""

    name = serializers.CharField(max_length=60)
    age = serializers.IntegerField(min_value=5, max_value=125)
    gender = serializers.ChoiceField(choices=Gender.choices)
    berth_preference = serializers.ChoiceField(
        choices=BerthPref.choices, required=False, default=BerthPref.NONE.value
    )
    concession_code = serializers.CharField(
        max_length=10, required=False, allow_null=True, allow_blank=True
    )


class HoldCreateSerializer(serializers.Serializer[Any]):
    """Body of POST /booking/holds."""

    run_id = serializers.IntegerField(min_value=1)
    from_station = serializers.RegexField(r"^[A-Za-z]{1,5}$")
    to_station = serializers.RegexField(r"^[A-Za-z]{1,5}$")
    class_code = serializers.RegexField(r"^[A-Za-z0-9]{1,3}$")
    quota_code = serializers.RegexField(r"^[A-Za-z]{1,3}$", required=False, default="GN")
    seat_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False,
        max_length=6,
    )  # fmt: skip
    auto_allocate = serializers.BooleanField(required=False, default=False)
    passengers = HoldPassengerSerializer(many=True, min_length=1, max_length=6)  # type: ignore[call-arg]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Exactly one of seat_ids / auto_allocate; counts must match; upper-case codes."""
        has_seats = bool(attrs.get("seat_ids"))
        if has_seats == bool(attrs["auto_allocate"]):
            raise serializers.ValidationError("Provide exactly one of seat_ids or auto_allocate.")
        if has_seats and len(attrs["seat_ids"]) != len(attrs["passengers"]):
            raise serializers.ValidationError(
                {"seat_ids": "Number of seats must equal number of passengers."}
            )
        for key in ("from_station", "to_station", "class_code", "quota_code"):
            attrs[key] = attrs[key].upper()
        return attrs


class HeldSeatSerializer(serializers.Serializer[Any]):
    """A held berth."""

    seat_id = serializers.IntegerField()
    label = serializers.CharField()  # type: ignore[assignment]
    berth_type = serializers.CharField()


class FareBreakupSerializer(serializers.Serializer[Any]):
    """Per-passenger fare components."""

    base = serializers.DecimalField(max_digits=10, decimal_places=2)
    reservation_fee = serializers.DecimalField(max_digits=10, decimal_places=2)
    superfast_charge = serializers.DecimalField(max_digits=10, decimal_places=2)
    tatkal_charge = serializers.DecimalField(max_digits=10, decimal_places=2)
    gst = serializers.DecimalField(max_digits=10, decimal_places=2)
    total = serializers.DecimalField(max_digits=10, decimal_places=2)


class FareQuoteSerializer(serializers.Serializer[Any]):
    """Fare quote for the whole group."""

    per_passenger = FareBreakupSerializer()
    pax_count = serializers.IntegerField()
    total = serializers.DecimalField(max_digits=10, decimal_places=2)


class HoldSerializer(serializers.Serializer[Any]):
    """Response of POST /booking/holds."""

    hold_id = serializers.IntegerField()
    expires_at = serializers.DateTimeField()
    seats = HeldSeatSerializer(many=True)
    fare_quote = FareQuoteSerializer()
    passengers = serializers.ListField(child=serializers.DictField())


class HoldStatusSerializer(serializers.Serializer[Any]):
    """Response of GET /booking/holds/{id}."""

    hold_id = serializers.IntegerField()
    status = serializers.CharField()
    expires_at = serializers.DateTimeField()
    seconds_left = serializers.IntegerField()
    seats = HeldSeatSerializer(many=True)
    run_id = serializers.IntegerField()
    train_no = serializers.CharField()
    train_name = serializers.CharField()
    journey_date = serializers.DateField()
    from_station = serializers.CharField()
    to_station = serializers.CharField()
    class_code = serializers.CharField()
    quota_code = serializers.CharField()
    passengers = serializers.ListField(child=serializers.DictField())
    fare_quote = FareQuoteSerializer()


class HoldPassengersUpdateSerializer(serializers.Serializer[Any]):
    """Body of PUT /booking/holds/{id}/passengers/."""

    passengers = HoldPassengerSerializer(many=True, min_length=1, max_length=6)  # type: ignore[call-arg]


class WaitlistCreateSerializer(serializers.Serializer[Any]):
    """Body of POST /booking/waitlist/ (RAC / waitlist booking when no berth is free)."""

    run_id = serializers.IntegerField(min_value=1)
    from_station = serializers.RegexField(r"^[A-Za-z]{1,5}$")
    to_station = serializers.RegexField(r"^[A-Za-z]{1,5}$")
    class_code = serializers.RegexField(r"^[A-Za-z0-9]{1,3}$")
    quota_code = serializers.RegexField(r"^[A-Za-z]{1,3}$", required=False, default="GN")
    passengers = HoldPassengerSerializer(many=True, min_length=1, max_length=6)  # type: ignore[call-arg]


class StationRefSerializer(serializers.Serializer[Any]):
    """Boarding or destination station of a booking."""

    code = serializers.CharField()
    name = serializers.CharField()
    departure = serializers.TimeField(required=False, allow_null=True)
    arrival = serializers.TimeField(required=False, allow_null=True)
    day_offset = serializers.IntegerField()


class BookingPassengerSerializer(serializers.Serializer[Any]):
    """Passenger row of a booking."""

    passenger_id = serializers.IntegerField()
    pax_seq = serializers.IntegerField()
    name = serializers.CharField()
    age = serializers.IntegerField()
    gender = serializers.CharField()
    status = serializers.CharField(help_text="Current status, e.g. CNF, RAC/5, WL/12, CAN")
    booking_status = serializers.CharField()
    coach = serializers.CharField(allow_null=True)
    berth_no = serializers.IntegerField(allow_null=True)
    berth_type = serializers.CharField(allow_null=True)
    seat_label = serializers.CharField(allow_null=True)
    fare = serializers.DecimalField(max_digits=10, decimal_places=2)


class PassengerStatusSerializer(serializers.Serializer[Any]):
    """Name and current status ("CNF", "RAC/2", "WL/7", "CAN") of one passenger."""

    name = serializers.CharField()
    status = serializers.CharField()


class BookingListItemSerializer(serializers.Serializer[Any]):
    """Row of GET /booking/bookings."""

    pnr = serializers.CharField()
    train_no = serializers.CharField()
    train_name = serializers.CharField()
    journey_date = serializers.DateField()
    class_code = serializers.CharField()
    quota_code = serializers.CharField()
    from_station = serializers.CharField()
    to_station = serializers.CharField(allow_null=True)
    pax_count = serializers.IntegerField()
    booking_status = serializers.CharField()
    total_fare = serializers.DecimalField(max_digits=10, decimal_places=2)
    booked_at = serializers.DateTimeField()
    passengers = PassengerStatusSerializer(many=True)


class BookingDetailSerializer(serializers.Serializer[Any]):
    """GET /booking/bookings/{pnr}."""

    pnr = serializers.CharField()
    booking_status = serializers.CharField()
    train_no = serializers.CharField()
    train_name = serializers.CharField()
    train_type = serializers.CharField()
    journey_date = serializers.DateField()
    class_code = serializers.CharField()
    quota_code = serializers.CharField()
    from_station = StationRefSerializer()
    to_station = StationRefSerializer()
    distance_km = serializers.IntegerField()
    pax_count = serializers.IntegerField()
    total_fare = serializers.DecimalField(max_digits=10, decimal_places=2)
    channel = serializers.CharField()
    booked_at = serializers.DateTimeField()
    passengers = BookingPassengerSerializer(many=True)


class PnrStatusRowSerializer(serializers.Serializer[Any]):
    """One passenger of GET /booking/pnr-status/{pnr}."""

    pnr = serializers.CharField()
    train_no = serializers.CharField()
    train_name = serializers.CharField()
    journey_date = serializers.DateField()
    class_code = serializers.CharField()
    quota_code = serializers.CharField()
    pax_seq = serializers.IntegerField()
    name = serializers.CharField()
    age = serializers.IntegerField()
    gender = serializers.CharField()
    booking_status = serializers.CharField()
    current_status = serializers.CharField()


class CancelRequestSerializer(serializers.Serializer[Any]):
    """Body of POST /bookings/{pnr}/cancel."""

    passenger_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False
    )
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True)


class CancelledPassengerSerializer(serializers.Serializer[Any]):
    """One cancelled passenger."""

    passenger_id = serializers.IntegerField()
    pax_seq = serializers.IntegerField()
    status_before = serializers.CharField()
    freed_seat_id = serializers.IntegerField(allow_null=True)
    cancellation_id = serializers.IntegerField()
    cancellation_charge = serializers.DecimalField(max_digits=10, decimal_places=2)
    refund_amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    refund_id = serializers.IntegerField(allow_null=True)


class CancelResultSerializer(serializers.Serializer[Any]):
    """Response of the cancel endpoint."""

    pnr = serializers.CharField()
    booking_status = serializers.CharField()
    passengers = CancelledPassengerSerializer(many=True)


class CancelPreviewRowSerializer(serializers.Serializer[Any]):
    """Refund estimate for one passenger."""

    passenger_id = serializers.IntegerField()
    pax_seq = serializers.IntegerField()
    name = serializers.CharField()
    status = serializers.CharField()
    fare = serializers.DecimalField(max_digits=10, decimal_places=2)
    cancellation_charge = serializers.DecimalField(max_digits=10, decimal_places=2)
    refund_amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    rule = serializers.CharField()
