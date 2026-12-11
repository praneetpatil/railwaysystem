"""Concurrency bookkeeping: transaction log, audit log, lock and deadlock events."""

import uuid

from django.db import models
from django.db.models.functions import Now

from apps.core.enums import (
    AbortReason,
    DeadlockSrc,
    Entity,
    Isolation,
    LockStrategy,
    TxnStatus,
    TxnType,
)
from apps.core.enums import (
    LockEvent as LockEventType,
)
from apps.core.fields import PgEnumField


class TransactionLog(models.Model):
    """rail.transaction_log.

    ``latency_ms`` is a stored generated column (read-only). The ``pg_xid`` (XID8)
    column keeps its database default and is intentionally not mapped.
    """

    txn_id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    request = models.ForeignKey(
        "booking.BookingRequest",
        models.DO_NOTHING,
        db_column="request_id",
        null=True,
        blank=True,
        related_name="+",
    )
    txn_type = PgEnumField(enum_name="txn_type_t", choices=TxnType.choices)
    lock_strategy = PgEnumField(enum_name="lock_strategy_t", choices=LockStrategy.choices)
    isolation_level = PgEnumField(enum_name="isolation_t", choices=Isolation.choices)
    status = PgEnumField(
        enum_name="txn_status_t",
        choices=TxnStatus.choices,
        default=TxnStatus.BEGIN,
        db_default=TxnStatus.BEGIN,
    )
    abort_reason = PgEnumField(
        enum_name="abort_reason_t", choices=AbortReason.choices, null=True, blank=True
    )
    retry_no = models.SmallIntegerField(default=0, db_default=0)
    started_at = models.DateTimeField(db_default=Now())
    ended_at = models.DateTimeField(null=True, blank=True)
    # GENERATED ALWAYS AS (EXTRACT(EPOCH FROM ended_at - started_at) * 1000) STORED in the DB.
    # The expression below is never emitted as DDL (managed=False); it only marks the column
    # as database-generated so Django never includes it in INSERT/UPDATE.
    latency_ms = models.GeneratedField(
        expression=models.ExpressionWrapper(
            models.F("retry_no") * 0,
            output_field=models.DecimalField(max_digits=12, decimal_places=3),
        ),
        output_field=models.DecimalField(max_digits=12, decimal_places=3),
        db_persist=True,
        null=True,
    )

    class Meta:
        managed = False
        db_table = "transaction_log"

    def __str__(self) -> str:
        return f"{self.txn_type} {self.txn_id} ({self.status})"


class AuditLog(models.Model):
    """rail.audit_log: every seat-state change traceable to a txn_id."""

    audit_id = models.BigAutoField(primary_key=True)
    txn_id = models.UUIDField(null=True, blank=True)
    actor_user_id = models.BigIntegerField(null=True, blank=True)
    entity_type = PgEnumField(enum_name="entity_t", choices=Entity.choices)
    entity_id = models.CharField(max_length=40)
    action = models.CharField(max_length=30)
    old_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    logged_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "audit_log"

    def __str__(self) -> str:
        return f"{self.entity_type}:{self.entity_id} {self.action}"


class LockEvent(models.Model):
    """rail.lock_events."""

    lock_event_id = models.BigAutoField(primary_key=True)
    txn_id = models.UUIDField()
    resource_key = models.CharField(max_length=60)
    event_type = PgEnumField(enum_name="lock_event_t", choices=LockEventType.choices)
    wait_ms = models.IntegerField(null=True, blank=True)
    thread_name = models.CharField(max_length=40, null=True, blank=True)
    event_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "lock_events"

    def __str__(self) -> str:
        return f"{self.event_type} {self.resource_key}"


class DeadlockEvent(models.Model):
    """rail.deadlock_events."""

    deadlock_id = models.BigAutoField(primary_key=True)
    detected_by = PgEnumField(enum_name="deadlock_src_t", choices=DeadlockSrc.choices)
    cycle_txns = models.JSONField()
    cycle_resources = models.JSONField(null=True, blank=True)
    victim_txn_id = models.UUIDField()
    victim_retried = models.BooleanField(default=False, db_default=False)
    detected_at = models.DateTimeField(db_default=Now())

    class Meta:
        managed = False
        db_table = "deadlock_events"

    def __str__(self) -> str:
        return f"deadlock {self.deadlock_id} ({self.detected_by})"
