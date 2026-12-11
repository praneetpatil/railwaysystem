"""Monitoring API serializers."""

from typing import Any

from rest_framework import serializers

from apps.monitoring.models import Alert, InvariantViolation, MetricsSnapshot


class AlertSerializer(serializers.ModelSerializer[Alert]):
    """An alert."""

    acknowledged_by_email = serializers.CharField(
        source="acknowledged_by.email", read_only=True, default=None
    )

    class Meta:
        model = Alert
        fields = (
            "alert_id",
            "severity",
            "source",
            "message",
            "ref_id",
            "raised_at",
            "acknowledged_by_email",
            "acknowledged_at",
        )


class InvariantViolationSerializer(serializers.ModelSerializer[InvariantViolation]):
    """An invariant violation."""

    class Meta:
        model = InvariantViolation
        fields = ("violation_id", "invariant_code", "run_id", "details", "detected_at", "resolved")


class SnapshotSerializer(serializers.ModelSerializer[MetricsSnapshot]):
    """One metrics snapshot (a point on the live chart)."""

    class Meta:
        model = MetricsSnapshot
        fields = (
            "snapshot_id",
            "captured_at",
            "throughput_tps",
            "latency_p50_ms",
            "latency_p95_ms",
            "latency_p99_ms",
            "avg_lock_wait_ms",
            "active_holds",
            "queue_depth",
            "commits",
            "aborts",
            "deadlocks",
            "active_threads",
        )


class CheckRunSerializer(serializers.Serializer[Any]):
    """Result of POST /monitoring/invariants/run."""

    found = serializers.IntegerField()
    new = serializers.IntegerField()
    alerts = serializers.IntegerField()
    resolved = serializers.IntegerField()


class SummarySerializer(serializers.Serializer[Any]):
    """Last-15-minutes KPIs."""

    window_minutes = serializers.IntegerField()
    strategy = serializers.CharField()
    isolation = serializers.CharField()
    throughput_tps = serializers.FloatField()
    latency_p95_ms = serializers.FloatField(allow_null=True)
    commits = serializers.IntegerField()
    aborts = serializers.IntegerField()
    abort_rate = serializers.FloatField()
    deadlocks = serializers.IntegerField()
    active_holds = serializers.IntegerField()
    wl_backlog = serializers.IntegerField()
    open_alerts = serializers.DictField(child=serializers.IntegerField())
    open_violations = serializers.IntegerField()
    latest_snapshot_id = serializers.IntegerField(allow_null=True)
