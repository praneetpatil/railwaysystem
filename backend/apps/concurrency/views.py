"""Concurrency admin API: strategy config, lock events, deadlocks, live lock waits."""

from typing import Any

from django.db import connection
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdmin, IsOps
from apps.concurrency.config import get_active_config, set_active_config
from apps.concurrency.models import DeadlockEvent, LockEvent
from apps.core.enums import Isolation, LockStrategy


class ConfigSerializer(serializers.Serializer[Any]):
    """Strategy and isolation level."""

    strategy = serializers.ChoiceField(choices=LockStrategy.choices)
    isolation = serializers.ChoiceField(choices=Isolation.choices)


class LockEventSerializer(serializers.ModelSerializer[LockEvent]):
    """A lock event."""

    class Meta:
        model = LockEvent
        fields = (
            "lock_event_id",
            "txn_id",
            "resource_key",
            "event_type",
            "wait_ms",
            "thread_name",
            "event_at",
        )


class DeadlockSerializer(serializers.ModelSerializer[DeadlockEvent]):
    """A detected deadlock."""

    class Meta:
        model = DeadlockEvent
        fields = (
            "deadlock_id",
            "detected_by",
            "cycle_txns",
            "cycle_resources",
            "victim_txn_id",
            "victim_retried",
            "detected_at",
        )


class ConfigView(APIView):
    """Read (OPS/ADMIN) or switch (ADMIN) the active strategy and isolation level."""

    def get_permissions(self) -> list[BasePermission]:
        """GET for OPS and ADMIN, PUT for ADMIN only."""
        return [IsAdmin() if self.request.method == "PUT" else IsOps()]

    @extend_schema(responses=ConfigSerializer, summary="Active concurrency configuration")
    def get(self, request: Request) -> Response:
        """Return the active strategy and isolation level."""
        cfg = get_active_config()
        return Response({"strategy": cfg.strategy, "isolation": cfg.isolation})

    @extend_schema(
        request=ConfigSerializer, responses=ConfigSerializer, summary="Switch strategy / isolation"
    )
    def put(self, request: Request) -> Response:
        """Switch at runtime (takes effect for the next transaction)."""
        ser = ConfigSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        cfg = set_active_config(
            ser.validated_data["strategy"], ser.validated_data["isolation"], request.user
        )
        return Response({"strategy": cfg.strategy, "isolation": cfg.isolation})


class LockEventListView(APIView):
    """Recent lock events, optionally for one transaction."""

    permission_classes = (IsOps,)

    @extend_schema(
        parameters=[
            OpenApiParameter("txn_id", OpenApiTypes.UUID, required=False),
            OpenApiParameter("since", OpenApiTypes.DATETIME, required=False),
        ],
        responses=LockEventSerializer(many=True),
        summary="Lock events",
    )
    def get(self, request: Request) -> Response:
        """Newest first, paginated."""
        qs = LockEvent.objects.order_by("-lock_event_id")
        if txn := request.query_params.get("txn_id"):
            qs = qs.filter(txn_id=serializers.UUIDField().run_validation(txn))
        if since := request.query_params.get("since"):
            qs = qs.filter(event_at__gte=serializers.DateTimeField().run_validation(since))
        paginator = PageNumberPagination()
        paginator.page_size = 200
        page = paginator.paginate_queryset(qs, request, view=self) or []
        return paginator.get_paginated_response(LockEventSerializer(page, many=True).data)


class DeadlockListView(APIView):
    """Recent deadlocks."""

    permission_classes = (IsOps,)

    @extend_schema(responses=DeadlockSerializer(many=True), summary="Deadlock events")
    def get(self, request: Request) -> Response:
        """Newest first, paginated."""
        paginator = PageNumberPagination()
        page = (
            paginator.paginate_queryset(
                DeadlockEvent.objects.order_by("-deadlock_id"), request, view=self
            )
            or []
        )
        return paginator.get_paginated_response(DeadlockSerializer(page, many=True).data)


class LiveWaitsView(APIView):
    """Sessions currently blocked on a lock (``v_live_lock_waits``)."""

    permission_classes = (IsOps,)

    @extend_schema(responses=OpenApiTypes.OBJECT, summary="Live lock waits from PostgreSQL")
    def get(self, request: Request) -> Response:
        """Rows of the PostgreSQL view for the current database."""
        with connection.cursor() as cur:
            cur.execute("SELECT * FROM v_live_lock_waits")
            cols = [c.name for c in cur.description or []]
            rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        return Response(rows)
