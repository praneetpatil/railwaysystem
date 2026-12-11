"""Concurrency logs admin (all read-only)."""

from django.contrib import admin

from apps.concurrency.models import AuditLog, DeadlockEvent, LockEvent, TransactionLog
from apps.core.admin import ReadOnlyAdmin


@admin.register(TransactionLog)
class TransactionLogAdmin(ReadOnlyAdmin):
    """Transaction log."""

    list_display = (
        "txn_id",
        "txn_type",
        "lock_strategy",
        "isolation_level",
        "status",
        "abort_reason",
        "retry_no",
        "started_at",
    )
    list_filter = (
        "txn_type",
        "status",
        "lock_strategy",
        "isolation_level",
        "abort_reason",
        "started_at",
    )
    search_fields = ("txn_id",)
    raw_id_fields = ("request",)


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    """Audit log."""

    list_display = ("audit_id", "txn_id", "entity_type", "entity_id", "action", "logged_at")
    list_filter = ("entity_type", "action", "logged_at")
    search_fields = ("txn_id", "entity_id")


@admin.register(LockEvent)
class LockEventAdmin(ReadOnlyAdmin):
    """Lock events."""

    list_display = ("lock_event_id", "txn_id", "resource_key", "event_type", "wait_ms", "event_at")
    list_filter = ("event_type", "event_at")
    search_fields = ("txn_id", "resource_key")


@admin.register(DeadlockEvent)
class DeadlockEventAdmin(ReadOnlyAdmin):
    """Deadlock events."""

    list_display = ("deadlock_id", "detected_by", "victim_txn_id", "victim_retried", "detected_at")
    list_filter = ("detected_by", "victim_retried", "detected_at")
