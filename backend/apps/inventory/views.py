"""Inventory endpoints: coaches, seat map, and admin run management."""

from typing import Any

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.accounts.permissions import IsAdmin
from apps.core.exceptions import NotFound
from apps.inventory import services
from apps.inventory.models import TrainRun
from apps.inventory.serializers import (
    BlockSerializer,
    CoachSerializer,
    JourneyQuerySerializer,
    RunAdminSerializer,
    SeatMapSerializer,
)

P_FROM = OpenApiParameter("from", str, description="Boarding station code")
P_TO = OpenApiParameter("to", str, description="Destination station code")


def _journey(request: Request, run_id: int) -> tuple[int, int, dict[str, Any]]:
    ser = JourneyQuerySerializer(
        data={
            "from_code": request.query_params.get("from"),
            "to_code": request.query_params.get("to"),
            "class_code": request.query_params.get("class"),
        }
    )
    if not ser.is_valid():
        errors = {{"from_code": "from", "to_code": "to", "class_code": "class"}.get(k, k): v
                  for k, v in ser.errors.items()}  # fmt: skip
        raise serializers.ValidationError(errors)
    data: dict[str, Any] = dict(ser.validated_data)
    from_seq, to_seq = services.resolve_journey(run_id, data["from_code"], data["to_code"])
    return from_seq, to_seq, data


class CoachListView(APIView):
    """Coaches of a run with free-berth counts for a journey."""

    authentication_classes = (JWTAuthentication,)
    permission_classes = (AllowAny,)

    @extend_schema(
        parameters=[P_FROM, P_TO, OpenApiParameter("class", str, required=False)],
        responses=CoachSerializer(many=True),
        summary="Coaches with available berth counts",
    )
    def get(self, request: Request, run_id: int) -> Response:
        """List coaches (optionally one class) for ``from -> to``."""
        from_seq, to_seq, data = _journey(request, run_id)
        coaches = services.list_coaches(run_id, from_seq, to_seq, data.get("class_code"))
        return Response(CoachSerializer(coaches, many=True).data)


class SeatMapView(APIView):
    """Berth layout of one coach with live status."""

    authentication_classes = (JWTAuthentication,)
    permission_classes = (AllowAny,)

    @extend_schema(
        parameters=[P_FROM, P_TO],
        responses=SeatMapSerializer,
        summary="Seat map of a coach for a journey",
    )
    def get(self, request: Request, run_id: int, run_coach_id: int) -> Response:
        """Aggregated status per berth; ``is_mine`` is set when a valid token is sent."""
        from_seq, to_seq, data = _journey(request, run_id)
        user_id = request.user.pk if request.user and request.user.is_authenticated else None
        seat_map = services.get_seat_map(run_id, run_coach_id, from_seq, to_seq, user_id)
        seat_map.update(
            {
                "from": data["from_code"],
                "to": data["to_code"],
                "from_seq": from_seq,
                "to_seq": to_seq,
            }
        )
        return Response(SeatMapSerializer(seat_map).data)


class AdminRunListView(APIView):
    """Admin list of runs."""

    permission_classes = (IsAdmin,)

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("date", OpenApiTypes.DATE, required=False),
        ],
        responses=RunAdminSerializer(many=True),
        summary="List runs (admin)",
    )
    def get(self, request: Request) -> Response:
        """Paginated runs filtered by ``status`` and journey ``date``."""
        qs = TrainRun.objects.select_related("train").order_by("journey_date", "run_id")
        if status_q := request.query_params.get("status"):
            qs = qs.filter(run_status=status_q.upper())
        if date_q := request.query_params.get("date"):
            field = serializers.DateField()
            qs = qs.filter(journey_date=field.run_validation(date_q))
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(qs, request, view=self) or []
        return paginator.get_paginated_response(RunAdminSerializer(page, many=True).data)


class AdminOpenRunView(APIView):
    """Open a run for booking."""

    permission_classes = (IsAdmin,)

    @extend_schema(request=None, responses=RunAdminSerializer, summary="Open a run (admin)")
    def post(self, request: Request, run_id: int) -> Response:
        """SCHEDULED -> OPEN (idempotent for OPEN runs)."""
        run = services.open_run(run_id)
        run = TrainRun.objects.select_related("train").get(pk=run.pk)
        return Response(RunAdminSerializer(run).data)


class _BlockBase(APIView):
    permission_classes = (IsAdmin,)
    action = "block"

    def post(self, request: Request, run_id: int) -> Response:
        """Block or unblock the given seats."""
        ser = BlockSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        if not TrainRun.objects.filter(pk=run_id).exists():
            raise NotFound(f"Run {run_id} not found.")
        fn = services.block_seats if self.action == "block" else services.unblock_seats
        changed = fn(
            run_id, d["seat_ids"], d["reason"], request.user, d.get("from_seq"), d.get("to_seq")
        )
        return Response({"changed": changed}, status=status.HTTP_200_OK)


class AdminBlockView(_BlockBase):
    """AVAILABLE -> BLOCKED."""

    action = "block"

    @extend_schema(
        request=BlockSerializer, responses={200: OpenApiTypes.OBJECT}, summary="Block seats"
    )
    def post(self, request: Request, run_id: int) -> Response:
        """Block seats."""
        return super().post(request, run_id)


class AdminUnblockView(_BlockBase):
    """BLOCKED -> AVAILABLE."""

    action = "unblock"

    @extend_schema(
        request=BlockSerializer, responses={200: OpenApiTypes.OBJECT}, summary="Unblock seats"
    )
    def post(self, request: Request, run_id: int) -> Response:
        """Unblock seats."""
        return super().post(request, run_id)
