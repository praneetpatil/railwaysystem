"""Payment serializers."""

from typing import Any

from rest_framework import serializers

from apps.core.enums import PayMethod


class CreateOrderSerializer(serializers.Serializer[Any]):
    """Body of POST /payments/order."""

    hold_id = serializers.IntegerField(min_value=1)
    method = serializers.ChoiceField(choices=PayMethod.choices)


class PrefillSerializer(serializers.Serializer[Any]):
    """Checkout prefill."""

    name = serializers.CharField()
    email = serializers.CharField()
    contact = serializers.CharField()


class OrderSerializer(serializers.Serializer[Any]):
    """Response of POST /payments/order."""

    payment_id = serializers.IntegerField()
    order_id = serializers.CharField()
    amount_paise = serializers.IntegerField()
    currency = serializers.CharField()
    key_id = serializers.CharField()
    prefill = PrefillSerializer()


class VerifySerializer(serializers.Serializer[Any]):
    """Body of POST /payments/verify (Razorpay checkout fields)."""

    payment_id = serializers.IntegerField(min_value=1)
    razorpay_order_id = serializers.CharField(max_length=64)
    razorpay_payment_id = serializers.CharField(max_length=64)
    razorpay_signature = serializers.CharField(max_length=128)


class PaymentResultSerializer(serializers.Serializer[Any]):
    """Outcome of verify / fake-complete."""

    payment_id = serializers.IntegerField()
    payment_status = serializers.CharField()
    pnr = serializers.CharField(allow_null=True)
    booking_status = serializers.CharField(allow_null=True)


class FakeCompleteSerializer(serializers.Serializer[Any]):
    """Body of POST /payments/fake/complete."""

    payment_id = serializers.IntegerField(min_value=1)
    outcome = serializers.ChoiceField(choices=["success", "fail"], required=False)
