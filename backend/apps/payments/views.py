"""Payment endpoints."""

from typing import Any

from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.booking.models import Booking, SeatHold
from apps.core.exceptions import NotFound
from apps.payments import services
from apps.payments.gateway import FakeGateway
from apps.payments.models import Payment
from apps.payments.serializers import (
    CreateOrderSerializer,
    FakeCompleteSerializer,
    OrderSerializer,
    PaymentResultSerializer,
    VerifySerializer,
)


def _result(payment: Payment, booking: Booking | None) -> dict[str, Any]:
    return {
        "payment_id": payment.payment_id,
        "payment_status": payment.status,
        "pnr": booking.pnr if booking else None,
        "booking_status": booking.booking_status if booking else None,
    }


class CreateOrderView(APIView):
    """Create (or reuse) the gateway order for a hold."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        request=CreateOrderSerializer, responses=OrderSerializer, summary="Create a payment order"
    )
    def post(self, request: Request) -> Response:
        """Order for an ACTIVE hold with at least 30 seconds left."""
        ser = CreateOrderSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = services.create_order(
            request.user,  # type: ignore[arg-type]
            ser.validated_data["hold_id"],
            ser.validated_data["method"],
        )
        return Response(OrderSerializer(data).data, status=status.HTTP_201_CREATED)


class VerifyView(APIView):
    """Checkout callback: verify the signature and capture."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        request=VerifySerializer, responses=PaymentResultSerializer, summary="Verify a payment"
    )
    def post(self, request: Request) -> Response:
        """Signature check, then the same handler as the webhook."""
        ser = VerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        payment, booking = services.verify_and_capture(
            request.user,  # type: ignore[arg-type]
            d["payment_id"],
            d["razorpay_order_id"],
            d["razorpay_payment_id"],
            d["razorpay_signature"],
        )
        return Response(PaymentResultSerializer(_result(payment, booking)).data)


@method_decorator(csrf_exempt, name="dispatch")
class WebhookView(APIView):
    """Razorpay webhook (signed, idempotent, no session / CSRF)."""

    authentication_classes: tuple[Any, ...] = ()
    permission_classes = (AllowAny,)
    throttle_classes: tuple[Any, ...] = ()

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT}, auth=[])
    def post(self, request: Request) -> Response:
        """400 on a bad signature; 200 for processed, duplicate and ignored events."""
        body: bytes = request._request.body
        outcome = services.handle_webhook(
            body,
            request.headers.get("X-Razorpay-Signature", ""),
            request.headers.get("X-Razorpay-Event-Id"),
        )
        return Response({"status": outcome})


class FakeCompleteView(APIView):
    """Complete a payment without a gateway (``PAYMENT_MODE=fake`` only)."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        request=FakeCompleteSerializer,
        responses=PaymentResultSerializer,
        summary="Fake mode: simulate the payment outcome",
    )
    def post(self, request: Request) -> Response:
        """``success`` confirms the booking, ``fail`` releases the hold."""
        if settings.PAYMENT_MODE != "fake":
            raise NotFound("Not found.")
        ser = FakeCompleteSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        payment = Payment.objects.filter(pk=ser.validated_data["payment_id"]).first()
        hold = SeatHold.objects.filter(pk=payment.hold_id).first() if payment else None
        if payment is None or hold is None or hold.user_id != request.user.pk:
            raise NotFound("Payment not found.")
        outcome = ser.validated_data.get("outcome")
        delay = 0
        if outcome is None:
            outcome, delay = FakeGateway().simulate_outcome()
            Payment.objects.filter(pk=payment.pk).update(simulated_delay_ms=delay)
        booking: Booking | None = None
        if outcome == "success":
            booking = services.handle_captured(payment.payment_id, f"fake_pay_{payment.payment_id}")
        else:
            services.handle_failed(payment.payment_id, "simulated failure")
        payment.refresh_from_db()
        return Response(PaymentResultSerializer(_result(payment, booking)).data)
