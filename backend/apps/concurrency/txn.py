"""``run_txn``: one logged, isolated, retried transaction for every booking-path service.

Each attempt: ``BEGIN`` -> ``SET TRANSACTION ISOLATION LEVEL`` -> ``SET LOCAL lock_timeout``
-> ``SET LOCAL rail.txn_id`` -> ``fn(ctx)``. ``transaction_log`` and ``lock_events`` are written
on the autonomous ``log`` connection so they survive rollbacks. Retryable failures (deadlock,
serialization failure, lock timeout, version conflict) back off and run ``fn`` again; domain
errors are never retried.
"""

import logging
import random
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.concurrency.config import CcConfig, get_active_config
from apps.concurrency.errors import DeadlockVictim, LockTimeout, VersionConflict
from apps.concurrency.locklog import LockEventCollector
from apps.concurrency.logdb import log_db
from apps.concurrency.models import DeadlockEvent, TransactionLog
from apps.core.enums import AbortReason, TxnStatus
from apps.core.exceptions import HoldExpired, NoSeatsAvailable, SeatTaken, TooMuchContention
from apps.monitoring import metrics

logger = logging.getLogger(__name__)
T = TypeVar("T")

RETRYABLE_SQLSTATES = {"40001", "40P01", "55P03", "57014"}


@dataclass
class TxnContext:
    """Passed to the function running inside :func:`run_txn`."""

    txn_id: uuid.UUID
    strategy: str
    isolation: str
    attempt: int = 0
    request_id: int | None = None  # set by fn once its booking_request exists
    events: LockEventCollector = field(init=False)
    app_locks_used: bool = False

    def __post_init__(self) -> None:
        """Create the lock-event collector for this attempt."""
        self.events = LockEventCollector(self.txn_id)

    def lock_app(self, resource: str, timeout: float = 5.0) -> None:
        """Take an application-level lock (Redis mutex + wait-for graph) until the txn ends."""
        from apps.concurrency.waitfor import default_app_lock

        default_app_lock().acquire(str(self.txn_id), resource, timeout=timeout)
        self.app_locks_used = True

    def release_app_locks(self) -> None:
        """Release application locks taken with :meth:`lock_app` (called by ``run_txn``)."""
        if self.app_locks_used:
            from apps.concurrency.waitfor import default_app_lock

            default_app_lock().release_all(str(self.txn_id))
            self.app_locks_used = False


def _sqlstate(exc: BaseException) -> str | None:
    cause = exc.__cause__ if isinstance(exc, DatabaseError) else None
    return getattr(cause, "sqlstate", None) or getattr(exc, "sqlstate", None)


def abort_reason_for(exc: BaseException) -> str:
    """Map an exception to an ``abort_reason_t`` value."""
    if isinstance(exc, (SeatTaken, NoSeatsAvailable)):
        return AbortReason.NO_SEATS.value
    if isinstance(exc, HoldExpired):
        return AbortReason.HOLD_EXPIRED.value
    if isinstance(exc, VersionConflict):
        return AbortReason.VERSION_CONFLICT.value
    if isinstance(exc, DeadlockVictim):
        return AbortReason.DEADLOCK_VICTIM.value
    if isinstance(exc, LockTimeout):
        return AbortReason.LOCK_TIMEOUT.value
    state = _sqlstate(exc)
    if state == "40P01":
        return AbortReason.DEADLOCK_VICTIM.value
    if state in {"55P03", "57014"}:
        return AbortReason.LOCK_TIMEOUT.value
    if state == "40001":
        return AbortReason.SERIALIZATION_FAILURE.value
    return AbortReason.ERROR.value


def is_retryable(exc: BaseException) -> bool:
    """Deadlock / serialization / lock-timeout errors and our own conflict signals."""
    if isinstance(exc, (VersionConflict, DeadlockVictim, LockTimeout)):
        return True
    return isinstance(exc, DatabaseError) and _sqlstate(exc) in RETRYABLE_SQLSTATES


def _record_postgres_deadlock(ctx: TxnContext, exc: BaseException, will_retry: bool) -> None:
    """Insert a ``deadlock_events`` row (``POSTGRES``) parsed from the error detail."""
    diag = getattr(exc.__cause__, "diag", None)
    detail = (getattr(diag, "message_detail", None) or "") if diag else ""
    pids = list(dict.fromkeys(re.findall(r"Process (\d+)", detail)))
    metrics.DEADLOCK_TOTAL.labels("POSTGRES").inc()
    with log_db() as alias:
        DeadlockEvent.objects.using(alias).create(
            detected_by="POSTGRES",
            cycle_txns=[f"pid:{p}" for p in pids] or [str(ctx.txn_id)],
            cycle_resources=[ln.strip() for ln in detail.splitlines() if ln.strip()] or None,
            victim_txn_id=ctx.txn_id,
            victim_retried=will_retry,
        )


def record_app_deadlock(
    cycle: list[str], resources: list[str], victim: str, will_retry: bool = True
) -> None:
    """Insert a ``deadlock_events`` row from the application wait-for graph."""
    metrics.DEADLOCK_TOTAL.labels("APP_WAIT_FOR_GRAPH").inc()
    with log_db() as alias:
        DeadlockEvent.objects.using(alias).create(
            detected_by="APP_WAIT_FOR_GRAPH",
            cycle_txns=cycle,
            cycle_resources=resources,
            victim_txn_id=uuid.UUID(victim),
            victim_retried=will_retry,
        )


def _update_log(txn_id: uuid.UUID, **fields: Any) -> None:
    with log_db() as alias:
        TransactionLog.objects.using(alias).filter(pk=txn_id).update(**fields)


def run_txn(
    txn_type: str,
    fn: Callable[[TxnContext], T],
    *,
    request_id: int | None = None,
    max_retries: int = 3,
) -> T:
    """Run ``fn`` in a logged transaction, retrying retryable failures.

    Returns ``fn``'s result. Domain errors propagate unchanged (after rollback and logging);
    when retries are exhausted ``TooMuchContention`` is raised.
    """
    cfg: CcConfig = get_active_config()
    txn_id = uuid.uuid4()
    with log_db() as alias:
        TransactionLog.objects.using(alias).create(
            txn_id=txn_id,
            txn_type=txn_type,
            lock_strategy=cfg.strategy,
            isolation_level=cfg.isolation,
            status=TxnStatus.BEGIN,
        )
    nested = connection.in_atomic_block  # inside an outer transaction isolation cannot be set
    attempt = 0
    while True:
        ctx = TxnContext(txn_id, cfg.strategy, cfg.isolation, attempt, request_id)
        try:
            with transaction.atomic():
                with connection.cursor() as cur:
                    if not nested:
                        level = cfg.isolation.replace("_", " ")
                        cur.execute(f"SET TRANSACTION ISOLATION LEVEL {level}")  # first statement
                    cur.execute(f"SET LOCAL lock_timeout = '{settings.CC_LOCK_TIMEOUT}'")
                    cur.execute(f"SET LOCAL rail.txn_id = '{txn_id}'")  # no snapshot taken
                result = fn(ctx)
        except BaseException as exc:
            ctx.release_app_locks()
            reason = abort_reason_for(exc)
            ctx.events.flush("timeout" if reason == AbortReason.LOCK_TIMEOUT.value else "abort")
            retryable = is_retryable(exc)
            will_retry = retryable and attempt < max_retries
            if reason == AbortReason.DEADLOCK_VICTIM.value and isinstance(exc, DatabaseError):
                _record_postgres_deadlock(ctx, exc, will_retry)
            elif isinstance(exc, DeadlockVictim):
                record_app_deadlock(exc.cycle, exc.resources, str(txn_id), will_retry)
            if will_retry:
                metrics.TXN_RETRY_TOTAL.labels(cfg.strategy).inc()
                logger.info(
                    "txn.retry",
                    extra={"txn_id": str(txn_id), "attempt": attempt, "reason": reason},
                )
                attempt += 1
                time.sleep(min(0.05 * 2**attempt, 0.5) * random.uniform(0.5, 1.5))
                continue
            metrics.TXN_ABORT_TOTAL.labels(reason, cfg.strategy).inc()
            _update_log(
                txn_id,
                status=TxnStatus.ABORTED,
                abort_reason=reason,
                retry_no=attempt,
                ended_at=timezone.now(),
            )
            if retryable:
                raise TooMuchContention(
                    details={"reason": reason, "attempts": attempt + 1}
                ) from exc
            raise
        ctx.release_app_locks()
        ctx.events.flush("commit")
        _update_log(
            txn_id,
            status=TxnStatus.COMMITTED,
            request_id=ctx.request_id,
            retry_no=attempt,
            ended_at=timezone.now(),
        )
        return result
