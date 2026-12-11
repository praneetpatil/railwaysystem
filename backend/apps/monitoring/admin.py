"""Monitoring admin."""

from django.contrib import admin

from apps.core.admin import ReadOnlyAdmin
from apps.core.admin_tables import register_table
from apps.monitoring.models import (
    Alert,
    InvariantViolation,
    LoadTestRun,
    MetricsSnapshot,
    VInvariantCheck,
)


@admin.register(InvariantViolation)
class InvariantViolationAdmin(ReadOnlyAdmin):
    """Invariant violations."""

    list_display = ("violation_id", "invariant_code", "run_id", "resolved", "detected_at")
    list_filter = ("invariant_code", "resolved", "detected_at")


@admin.register(Alert)
class AlertAdmin(ReadOnlyAdmin):
    """Alerts."""

    list_display = ("alert_id", "severity", "source", "message", "raised_at", "acknowledged_at")
    list_filter = ("severity", "source", "raised_at")
    search_fields = ("message", "ref_id")
    raw_id_fields = ("acknowledged_by",)


@admin.register(MetricsSnapshot)
class MetricsSnapshotAdmin(ReadOnlyAdmin):
    """Metrics snapshots."""

    list_display = (
        "snapshot_id",
        "captured_at",
        "throughput_tps",
        "latency_p95_ms",
        "active_holds",
        "queue_depth",
    )
    list_filter = ("captured_at",)
    raw_id_fields = ("load_test",)


@admin.register(LoadTestRun)
class LoadTestRunAdmin(ReadOnlyAdmin):
    """Load-test runs."""

    list_display = (
        "load_test_id",
        "scenario_name",
        "lock_strategy",
        "isolation_level",
        "concurrent_users",
        "double_bookings",
        "started_at",
    )
    list_filter = ("lock_strategy", "isolation_level", "started_at")
    search_fields = ("scenario_name",)


register_table(
    VInvariantCheck,
    list_display=("invariant_code", "run_id", "details"),
    search_fields=(),
    list_filter=("invariant_code",),
)
