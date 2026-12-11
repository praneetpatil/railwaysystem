"""Monitoring models: invariant violations, alerts, metrics, load-test runs, invariant view."""

from django.db import models
from django.db.models.functions import Now

from apps.core.enums import AlertSrc, Invariant, Isolation, LockStrategy, Severity
from apps.core.fields import PgEnumField


class InvariantViolation(models.Model):
    """rail.invariant_violations."""

    violation_id = models.BigAutoField(primary_key=True)
    invariant_code = PgEnumField(enum_name="invariant_t", choices=Invariant.choices)
    run_id = models.BigIntegerField(null=True, blank=True)
    details = models.JSONField()
    detected_at = models.DateTimeField(db_default=Now())
    resolved = models.BooleanField(default=False, db_default=False)

    class Meta:
        managed = False
        db_table = "invariant_violations"

    def __str__(self) -> str:
        return f"{self.invariant_code} (run {self.run_id})"


class Alert(models.Model):
    """rail.alerts."""

    alert_id = models.BigAutoField(primary_key=True)
    severity = PgEnumField(enum_name="severity_t", choices=Severity.choices)
    source = PgEnumField(enum_name="alert_src_t", choices=AlertSrc.choices)
    message = models.CharField(max_length=255)
    ref_id = models.CharField(max_length=40, null=True, blank=True)
    raised_at = models.DateTimeField(db_default=Now())
    acknowledged_by = models.ForeignKey(
        "accounts.User",
        models.DO_NOTHING,
        db_column="acknowledged_by",
        null=True,
        blank=True,
        related_name="+",
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "alerts"

    def __str__(self) -> str:
        return f"[{self.severity}] {self.message}"


class LoadTestRun(models.Model):
    """rail.load_test_runs (``double_bookings`` must be 0 by CHECK)."""

    load_test_id = models.BigAutoField(primary_key=True)
    scenario_name = models.CharField(max_length=60)
    lock_strategy = PgEnumField(enum_name="lock_strategy_t", choices=LockStrategy.choices)
    isolation_level = PgEnumField(enum_name="isolation_t", choices=Isolation.choices)
    concurrent_users = models.IntegerField()
    total_requests = models.IntegerField()
    hold_ttl_sec = models.SmallIntegerField()
    payment_fail_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0, db_default=0)
    successful_bookings = models.IntegerField(null=True, blank=True)
    failed_requests = models.IntegerField(null=True, blank=True)
    double_bookings = models.IntegerField(null=True, blank=True)
    deadlocks = models.IntegerField(null=True, blank=True)
    avg_throughput_tps = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    p95_latency_ms = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    started_at = models.DateTimeField(db_default=Now())
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "load_test_runs"

    def __str__(self) -> str:
        return f"{self.scenario_name} ({self.lock_strategy})"


class MetricsSnapshot(models.Model):
    """rail.metrics_snapshots."""

    snapshot_id = models.BigAutoField(primary_key=True)
    load_test = models.ForeignKey(
        LoadTestRun,
        models.DO_NOTHING,
        db_column="load_test_id",
        null=True,
        blank=True,
        related_name="snapshots",
    )
    captured_at = models.DateTimeField(db_default=Now())
    throughput_tps = models.DecimalField(max_digits=10, decimal_places=2)
    latency_p50_ms = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    latency_p95_ms = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    latency_p99_ms = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    avg_lock_wait_ms = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    active_holds = models.IntegerField(null=True, blank=True)
    queue_depth = models.IntegerField(null=True, blank=True)
    commits = models.IntegerField(null=True, blank=True)
    aborts = models.IntegerField(null=True, blank=True)
    deadlocks = models.IntegerField(null=True, blank=True)
    active_threads = models.SmallIntegerField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = "metrics_snapshots"

    def __str__(self) -> str:
        return f"snapshot {self.snapshot_id} @ {self.captured_at}"


class VInvariantCheck(models.Model):
    """rail.v_invariant_check (read-only view; no real PK, so a composite of its columns)."""

    pk = models.CompositePrimaryKey("invariant_code", "run_id")
    invariant_code = PgEnumField(enum_name="invariant_t", choices=Invariant.choices)
    run_id = models.BigIntegerField()
    details = models.JSONField()

    class Meta:
        managed = False
        db_table = "v_invariant_check"

    def __str__(self) -> str:
        return f"{self.invariant_code} (run {self.run_id})"
