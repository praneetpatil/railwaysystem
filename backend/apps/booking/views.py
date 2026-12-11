"""Booking endpoints: holds, bookings, e-ticket and public PNR status."""

import uuid
from typing import Any

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.accounts.permissions import STAFF_ROLES, IsOwnerOrStaff
from apps.booking import services
from apps.booking.serializers import (
    BookingDetailSerializer,
    BookingListItemSerializer,
    CancelPreviewRowSerializer,
    CancelRequestSerializer,
    CancelResultSerializer,
    HoldCreateSerializer,
    HoldPassengersUpdateSerializer,
    HoldSerializer,
    HoldStatusSerializer,
    PnrStatusRowSerializer,
    WaitlistCreateSerializer,
)
from apps.booking.services.read import (
    booking_summary,
    destination_codes,
    get_booking_or_404,
    passenger_statuses,
    pnr_status,
    user_bookings,
)
from apps.booking.services.ticket import render_ticket_pdf
from apps.waitlist.services import cancel_passengers, preview_cancellation


class HoldCreateView(APIView):
    """Create a seat hold."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        request=HoldCreateSerializer,
        parameters=[
            OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=False)
        ],
        responses={201: HoldSerializer, 200: HoldSerializer},
        summary="Hold berths for 10 minutes (explicit seats or auto-allocation)",
    )
    def post(self, request: Request) -> Response:
        """201 for a new hold, 200 when an Idempotency-Key replays an earlier one."""
        ser = HoldCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        key: uuid.UUID | None = None
        if raw := request.headers.get("Idempotency-Key"):
            try:
                key = uuid.UUID(raw)
            except ValueError as exc:
                raise serializers.ValidationError({"Idempotency-Key": "Must be a UUID."}) from exc
        d = ser.validated_data
        result = services.create_hold(
            request.user,  # type: ignore[arg-type]
            run_id=d["run_id"],
            from_station=d["from_station"],
            to_station=d["to_station"],
            class_code=d["class_code"],
            quota_code=d["quota_code"],
            passengers=d["passengers"],
            seat_ids=d.get("seat_ids"),
            auto_allocate=d["auto_allocate"],
            idempotency_key=key,
        )
        body = HoldSerializer(
            {
                "hold_id": result.hold.hold_id,
                "expires_at": result.hold.expires_at,
                "seats": result.seats,
                "fare_quote": result.fare_quote,
                "passengers": result.passengers,
            }
        ).data
        return Response(
            body, status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
        )


class HoldDetailView(APIView):
    """Inspect or release an owned hold."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(responses=HoldStatusSerializer, summary="Hold status and seconds left")
    def get(self, request: Request, hold_id: int) -> Response:
        """Return status and ``seconds_left`` (owner only)."""
        data = services.get_hold(hold_id, request.user)  # type: ignore[arg-type]
        return Response(HoldStatusSerializer(data).data)

    @extend_schema(responses={204: None}, summary="Release a hold")
    def delete(self, request: Request, hold_id: int) -> Response:
        """Release the hold and free its seats (owner only)."""
        services.release_hold(hold_id, request.user)  # type: ignore[arg-type]
        return Response(status=status.HTTP_204_NO_CONTENT)


class HoldPassengersView(APIView):
    """Passenger details of an owned hold (entered after the berths are held)."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        request=HoldPassengersUpdateSerializer,
        responses=HoldPassengersUpdateSerializer,
        summary="Set the passengers of an active hold",
    )
    def put(self, request: Request, hold_id: int) -> Response:
        """Same head count as the hold; keeps the berths and the remaining hold time."""
        ser = HoldPassengersUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        saved = services.update_hold_passengers(
            hold_id,
            request.user,  # type: ignore[arg-type]
            [dict(p) for p in ser.validated_data["passengers"]],
        )
        return Response({"passengers": saved})


class WaitlistCreateView(APIView):
    """Book RAC / waitlist positions when no confirmed berth is free."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        request=WaitlistCreateSerializer,
        parameters=[
            OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=False)
        ],
        responses={201: BookingDetailSerializer},
        summary="Book RAC / waitlist positions",
    )
    def post(self, request: Request) -> Response:
        """Creates the booking with RAC / WL passengers (no seats are held)."""
        ser = WaitlistCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        key: uuid.UUID | None = None
        if raw := request.headers.get("Idempotency-Key"):
            try:
                key = uuid.UUID(raw)
            except ValueError as exc:
                raise serializers.ValidationError({"Idempotency-Key": "Must be a UUID."}) from exc
        d = ser.validated_data
        booking = services.create_waitlisted_booking(
            request.user,  # type: ignore[arg-type]
            run_id=d["run_id"],
            from_station=d["from_station"].upper(),
            to_station=d["to_station"].upper(),
            class_code=d["class_code"].upper(),
            quota_code=d["quota_code"].upper(),
            passengers=[dict(p) for p in d["passengers"]],
            idempotency_key=key,
        )
        return Response(
            BookingDetailSerializer(booking_summary(booking)).data,
            status=status.HTTP_201_CREATED,
        )


class BookingListView(APIView):
    """My bookings."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, required=False, description="e.g. CONFIRMED, RAC"),
            OpenApiParameter("when", str, required=False, enum=["upcoming", "past"]),
        ],
        responses=BookingListItemSerializer(many=True),
        summary="My bookings (newest first)",
    )
    def get(self, request: Request) -> Response:
        """Paginated list with optional ``status`` and ``when`` filters."""
        qs = user_bookings(
            request.user,  # type: ignore[arg-type]
            request.query_params.get("status"),
            request.query_params.get("when"),
        )
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(qs, request, view=self) or []
        dest = destination_codes(page)
        pax = passenger_statuses(page)
        rows: list[dict[str, Any]] = [
            {
                "pnr": b.pnr,
                "train_no": b.run.train_id,
                "train_name": b.run.train.train_name,
                "journey_date": b.run.journey_date,
                "class_code": b.travel_class_id,
                "quota_code": b.quota_id,
                "from_station": b.boarding_id,
                "to_station": dest.get((b.run.train_id, b.to_seq)),
                "pax_count": b.pax_count,
                "booking_status": b.booking_status,
                "total_fare": b.total_fare,
                "booked_at": b.booked_at,
                "passengers": pax.get(b.pnr, []),
            }
            for b in page
        ]
        return paginator.get_paginated_response(BookingListItemSerializer(rows, many=True).data)


class BookingDetailView(APIView):
    """One booking with passengers (owner or staff)."""

    permission_classes = (IsOwnerOrStaff,)

    @extend_schema(responses=BookingDetailSerializer, summary="Booking detail")
    def get(self, request: Request, pnr: str) -> Response:
        """Full detail; other passengers get 403."""
        booking = get_booking_or_404(pnr)
        self.check_object_permissions(request, booking)
        return Response(BookingDetailSerializer(booking_summary(booking)).data)


class TicketPdfView(APIView):
    """E-ticket as PDF."""

    permission_classes = (IsOwnerOrStaff,)

    @extend_schema(
        responses={(200, "application/pdf"): OpenApiTypes.BINARY}, summary="E-ticket PDF"
    )
    def get(self, request: Request, pnr: str) -> HttpResponse:
        """PDF bytes (cached an hour); 503 if the PDF engine is not installed."""
        booking = get_booking_or_404(pnr)
        self.check_object_permissions(request, booking)
        pdf = render_ticket_pdf(booking)
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="ticket-{pnr}.pdf"'
        return response


class PnrStatusView(APIView):
    """Public PNR status (names masked for anyone but the owner or staff)."""

    authentication_classes = (JWTAuthentication,)
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "pnr"

    @extend_schema(responses=PnrStatusRowSerializer(many=True), summary="PNR status")
    def get(self, request: Request, pnr: str) -> Response:
        """Status per passenger from ``v_pnr_status``."""
        full = False
        if request.user and request.user.is_authenticated:
            booking = get_booking_or_404(pnr)
            full = booking.user_id == request.user.pk or (
                getattr(request.user, "role_code", None) in STAFF_ROLES
            )
        rows = pnr_status(pnr, full_names=full)
        return Response(PnrStatusRowSerializer(rows, many=True).data)


class CancelView(APIView):
    """Cancel some or all passengers of a booking."""

    permission_classes = (IsOwnerOrStaff,)

    @extend_schema(
        request=CancelRequestSerializer,
        responses=CancelResultSerializer,
        summary="Cancel passengers (all when passenger_ids is omitted)",
    )
    def post(self, request: Request, pnr: str) -> Response:
        """Cancel, refund and trigger promotion; 409 CHART_PREPARED after charting."""
        booking = get_booking_or_404(pnr)
        self.check_object_permissions(request, booking)
        ser = CancelRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = cancel_passengers(
            request.user,  # type: ignore[arg-type]
            pnr,
            ser.validated_data.get("passenger_ids"),
            ser.validated_data.get("reason"),
        )
        return Response(
            CancelResultSerializer(
                {
                    "pnr": result.pnr,
                    "booking_status": result.booking_status,
                    "passengers": [vars(p) for p in result.passengers],
                }
            ).data
        )


class CancelPreviewView(APIView):
    """Refund estimate before cancelling."""

    permission_classes = (IsOwnerOrStaff,)

    @extend_schema(
        parameters=[
            OpenApiParameter("passenger_ids", str, required=False, description="comma separated")
        ],
        responses=CancelPreviewRowSerializer(many=True),
        summary="Refund preview",
    )
    def get(self, request: Request, pnr: str) -> Response:
        """Charge and refund per passenger if cancelled now."""
        booking = get_booking_or_404(pnr)
        self.check_object_permissions(request, booking)
        raw = request.query_params.get("passenger_ids", "")
        try:
            ids = [int(x) for x in raw.split(",") if x.strip()] or None
        except ValueError as exc:
            raise serializers.ValidationError(
                {"passenger_ids": "Comma separated integers."}
            ) from exc
        return Response(CancelPreviewRowSerializer(preview_cancellation(pnr, ids), many=True).data)
