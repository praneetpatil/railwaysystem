"""Monitoring API (OPS or ADMIN) and the protected ``/metrics`` endpoint."""

import ipaddress
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db.models import Count
from django.http import HttpRequest, HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django_prometheus.exports import ExportToDjangoView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsOps
from apps.booking.models import SeatHold
from apps.concurrency.config import get_active_config
from apps.concurrency.models import DeadlockEvent, TransactionLog
from apps.core.exceptions import NotFound
from apps.monitoring import invariants
from apps.monitoring.models import Alert, InvariantViolation, MetricsSnapshot
from apps.monitoring.serializers import (
    AlertSerializer,
    CheckRunSerializer,
    InvariantViolationSerializer,
    SnapshotSerializer,
    SummarySerializer,
)
from apps.waitlist.models import WaitlistQueue

SUMMARY_WINDOW_MINUTES = 15
MAX_SNAPSHOTS = 500


def metrics_view(request: HttpRequest) -> HttpResponse:
    """Prometheus exposition; restricted to ``METRICS_ALLOWED_IPS`` when that list is set."""
    allowed: list[str] = list(getattr(settings, "METRICS_ALLOWED_IPS", []))
    if allowed:
        try:
            ip = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
        except ValueError:
            return HttpResponseForbidden("forbidden")
        if not any(ip in ipaddress.ip_network(n, strict=False) for n in allowed):
            return HttpResponseForbidden("forbidden")
    return ExportToDjangoView(request)  # type: ignore[no-any-return]


def _bool(request: Request, name: str) -> bool:
    return request.query_params.get(name, "").lower() in ("1", "true", "yes")


class SummaryView(APIView):
    """KPIs of the last 15 minutes plus the active strategy."""

    permission_classes = (IsOps,)

    @extend_schema(responses=SummarySerializer, summary="Monitoring summary (last 15 minutes)")
    def get(self, request: Request) -> Response:
        """Throughput, p95 latency, abort rate, deadlocks, holds, backlog, open alerts."""
        now = timezone.now()
        since = now - timedelta(minutes=SUMMARY_WINDOW_MINUTES)
        snaps = MetricsSnapshot.objects.filter(captured_at__gte=since).order_by("captured_at")
        latest = snaps.last()
        commits = (
            TransactionLog.objects.using("default")
            .filter(status="COMMITTED", ended_at__gte=since)
            .count()
        )
        aborts = TransactionLog.objects.filter(status="ABORTED", ended_at__gte=since).count()
        total = commits + aborts
        p95 = latest.latency_p95_ms if latest else None
        cfg = get_active_config()
        open_alerts = {
            row["severity"]: row["n"]
            for row in Alert.objects.filter(acknowledged_at__isnull=True)
            .values("severity")
            .annotate(n=Count("pk"))
        }
        body = {
            "window_minutes": SUMMARY_WINDOW_MINUTES,
            "strategy": cfg.strategy,
            "isolation": cfg.isolation,
            "throughput_tps": round(commits / (SUMMARY_WINDOW_MINUTES * 60), 3),
            "latency_p95_ms": float(p95) if p95 is not None else None,
            "commits": commits,
            "aborts": aborts,
            "abort_rate": round(aborts / total, 4) if total else 0.0,
            "deadlocks": DeadlockEvent.objects.filter(detected_at__gte=since).count(),
            "active_holds": SeatHold.objects.filter(status="ACTIVE", expires_at__gt=now).count(),
            "wl_backlog": WaitlistQueue.objects.filter(queue_type="WL").count(),
            "open_alerts": open_alerts,
            "open_violations": InvariantViolation.objects.filter(resolved=False).count(),
            "latest_snapshot_id": latest.snapshot_id if latest else None,
        }
        return Response(SummarySerializer(body).data)


class AlertListView(APIView):
    """Alerts, newest first."""

    permission_classes = (IsOps,)

    @extend_schema(
        parameters=[OpenApiParameter("open", bool, required=False)],
        responses=AlertSerializer(many=True),
        summary="List alerts (open=true: not acknowledged)",
    )
    def get(self, request: Request) -> Response:
        """Paginated alerts."""
        qs = Alert.objects.select_related("acknowledged_by").order_by("-alert_id")
        if _bool(request, "open"):
            qs = qs.filter(acknowledged_at__isnull=True)
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(qs, request, view=self) or []
        return paginator.get_paginated_response(AlertSerializer(page, many=True).data)


class AlertAckView(APIView):
    """Acknowledge an alert."""

    permission_classes = (IsOps,)

    @extend_schema(request=None, responses=AlertSerializer, summary="Acknowledge an alert")
    def post(self, request: Request, alert_id: int) -> Response:
        """Idempotent: an already acknowledged alert is returned unchanged."""
        alert = Alert.objects.filter(pk=alert_id).first()
        if alert is None:
            raise NotFound(f"Alert {alert_id} not found.")
        if alert.acknowledged_at is None:
            Alert.objects.filter(pk=alert_id, acknowledged_at__isnull=True).update(
                acknowledged_by=request.user, acknowledged_at=timezone.now()
            )
        alert = Alert.objects.select_related("acknowledged_by").get(pk=alert_id)
        return Response(AlertSerializer(alert).data, status=status.HTTP_200_OK)


class InvariantListView(APIView):
    """Invariant violations, newest first."""

    permission_classes = (IsOps,)

    @extend_schema(
        parameters=[OpenApiParameter("open", bool, required=False)],
        responses=InvariantViolationSerializer(many=True),
        summary="List invariant violations (open=true: unresolved)",
    )
    def get(self, request: Request) -> Response:
        """Paginated violations."""
        qs = InvariantViolation.objects.order_by("-violation_id")
        if _bool(request, "open"):
            qs = qs.filter(resolved=False)
        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(qs, request, view=self) or []
        return paginator.get_paginated_response(InvariantViolationSerializer(page, many=True).data)


class InvariantRunView(APIView):
    """Run the invariant checker now."""

    permission_classes = (IsOps,)

    @extend_schema(request=None, responses=CheckRunSerializer, summary="Run all invariant checks")
    def post(self, request: Request) -> Response:
        """Check, record, alert and auto-resolve; returns the counts."""
        r = invariants.run_all_checks()
        return Response(
            CheckRunSerializer(
                {"found": r.found, "new": r.new, "alerts": r.alerts, "resolved": r.resolved}
            ).data
        )


class SnapshotListView(APIView):
    """Metric snapshots for the live chart (oldest first)."""

    permission_classes = (IsOps,)

    @extend_schema(
        parameters=[OpenApiParameter("since", OpenApiTypes.DATETIME, required=False)],
        responses=SnapshotSerializer(many=True),
        summary="Metric snapshots since a time (default: last 15 minutes, max 500)",
    )
    def get(self, request: Request) -> Response:
        """Snapshots in ascending order."""
        raw = request.query_params.get("since")
        since: Any = (
            serializers.DateTimeField().run_validation(raw)
            if raw
            else timezone.now() - timedelta(minutes=SUMMARY_WINDOW_MINUTES)
        )
        rows = MetricsSnapshot.objects.filter(captured_at__gte=since).order_by("captured_at")[
            :MAX_SNAPSHOTS
        ]
        return Response(SnapshotSerializer(rows, many=True).data)
