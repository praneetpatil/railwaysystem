# ruff: noqa: E501, F811
"""Module 11 tests: expiry job, periodic schedule, task lock, refunds, metrics, cleanup, logging."""

import importlib
import logging
import threading
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.apps import apps as django_apps
from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone
from django_celery_beat.models import PeriodicTask
from django_redis import get_redis_connection

from apps.booking.models import Booking, SeatHold
from apps.booking.services import expire as expire_module
from apps.booking.services.expire import expire_holds as expire_service
from apps.booking.services.hold import pax_key, seat_lock_key
from apps.booking.tasks import expire_holds
from apps.booking.tests.test_confirm import pay  # noqa: F401
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    held_rows,
    hold,
    world,
)
from apps.concurrency.models import LockEvent, TransactionLog
from apps.core import tasklock
from apps.core.tasklock import single_instance
from apps.inventory.models import TrainRun
from apps.inventory.services import create_run
from apps.inventory.tasks import open_runs
from apps.monitoring import services as monitoring_services
from apps.monitoring.models import InvariantViolation, MetricsSnapshot
from apps.monitoring.tasks import cleanup_logs, run_invariant_checks, snapshot_metrics
from apps.payments.models import Payment, Refund
from apps.payments.tasks import process_refunds, retry_confirmations
from apps.realtime import publish
from apps.waitlist.tasks import prepare_charts

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])


@pytest.fixture(autouse=True)
def clean_monitoring() -> Any:
    yield
    MetricsSnapshot.objects.all().delete()
    InvariantViolation.objects.all().delete()
    TransactionLog.objects.using("log").all().delete()


def expire_now(hold_id: int, seconds_ago: int = 5) -> None:
    SeatHold.objects.filter(pk=hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=seconds_ago),
    )


def statuses(world: Any, seat: int) -> list[str]:
    return [r.status for r in held_rows(world.run.run_id, seat)]


# --- expire_holds -----------------------------------------------------------------------------------
def test_expire_frees_exactly_the_expired_holds_and_skips_one_being_converted(
    world: Any, monkeypatch: Any
) -> None:
    a = hold(world, 0, [world.seats[0], world.seats[1]])
    b = hold(world, 1, [world.seats[2]])
    c = hold(world, 2, [world.seats[3]])
    d = hold(world, 3, [world.seats[4]])
    payment = Payment.objects.create(
        hold_id=a.hold.hold_id,
        amount="100.00",
        method="UPI",
        status="INITIATED",
        gateway_order_id="order_x",
    )
    for h in (a, b, c):
        expire_now(h.hold.hold_id)
    events: list[tuple[int, str]] = []
    monkeypatch.setattr(
        publish, "user_event", lambda uid, ev, payload=None: events.append((uid, ev))
    )
    redis = get_redis_connection("default")
    assert redis.exists(seat_lock_key(world.run.run_id, world.seats[0], 1, 4)) and redis.exists(
        pax_key(a.hold.hold_id)
    )

    locked, release = threading.Event(), threading.Event()

    def converter() -> None:  # a confirm/release that holds the row lock of hold C
        try:
            with transaction.atomic():
                SeatHold.objects.select_for_update().get(pk=c.hold.hold_id)
                locked.set()
                release.wait(30)
        finally:
            connections.close_all()

    t = threading.Thread(target=converter)
    t.start()
    assert locked.wait(10)
    try:
        result = expire_holds.apply().get()
    finally:
        release.set()
        t.join()

    assert result == {"expired": 2, "seats_freed": 3}
    assert [statuses(world, s) for s in world.seats[:2]] == [["AVAILABLE"] * 3] * 2
    assert statuses(world, world.seats[2]) == ["AVAILABLE"] * 3
    assert statuses(world, world.seats[3]) == ["HELD"] * 3  # C was locked: untouched
    assert statuses(world, world.seats[4]) == ["HELD"] * 3  # D has not expired
    states = [SeatHold.objects.get(pk=h.hold.hold_id).status for h in (a, b, c, d)]
    assert states == ["EXPIRED", "EXPIRED", "ACTIVE", "ACTIVE"]
    assert all(
        r.hold_id is None and r.version == 2 for r in held_rows(world.run.run_id, world.seats[0])
    )
    assert Payment.objects.get(pk=payment.pk).status == "TIMEOUT"
    assert not redis.exists(
        seat_lock_key(world.run.run_id, world.seats[0], 1, 4)
    ) and not redis.exists(pax_key(a.hold.hold_id))
    assert redis.exists(seat_lock_key(world.run.run_id, world.seats[4], 1, 4))  # D keeps its key
    assert sorted(events) == sorted(
        [(world.users[0].pk, "HOLD_EXPIRED"), (world.users[1].pk, "HOLD_EXPIRED")]
    )
    log = TransactionLog.objects.using("log").filter(txn_type="EXPIRE", status="COMMITTED")
    assert log.count() == 1

    again = expire_holds.apply().get()  # C is free now
    assert again == {"expired": 1, "seats_freed": 1}
    assert statuses(world, world.seats[3]) == ["AVAILABLE"] * 3
    assert expire_holds.apply().get() == {"expired": 0, "seats_freed": 0}  # idempotent
    assert statuses(world, world.seats[4]) == ["HELD"] * 3
    assert hold(world, 5, [world.seats[0]]).created  # and the seat can be booked again


def test_expire_respects_the_batch_size_and_never_touches_closed_holds(world: Any) -> None:
    holds = [hold(world, i, [world.seats[i]]) for i in range(3)]
    for h in holds:
        expire_now(h.hold.hold_id)
    SeatHold.objects.filter(pk=holds[2].hold.hold_id).update(
        status="RELEASED", closed_at=timezone.now()
    )
    first = expire_service(batch_size=1)
    assert first.expired == 1 and first.hold_ids == [holds[0].hold.hold_id]
    second = expire_service(batch_size=10)
    assert second.hold_ids == [holds[1].hold.hold_id]
    assert statuses(world, world.seats[2]) == ["HELD"] * 3  # RELEASED holds are ignored


def test_expired_hold_with_payment_later_captured_is_refunded(world: Any) -> None:
    """The job marks the payment TIMEOUT; a late capture still ends in a refund, not a booking."""
    from apps.payments import services

    h = hold(world, 0, [world.seats[0]])
    p = Payment.objects.create(
        hold_id=h.hold.hold_id,
        amount="185.00",
        method="UPI",
        status="INITIATED",
        gateway_order_id="order_t",
    )
    expire_now(h.hold.hold_id)
    expire_holds.apply().get()
    assert Payment.objects.get(pk=p.pk).status == "TIMEOUT"
    assert services.handle_captured(p.payment_id, "pay_t") is None
    assert Payment.objects.get(pk=p.pk).status == "REFUNDED" and Booking.objects.count() == 0


# --- schedule, routes ------------------------------------------------------------------------------------
def test_periodic_tasks_are_registered() -> None:
    """The schedule defined by migration core/0005 (re-applied: Django's test flush empties it)."""
    importlib.import_module("apps.core.migrations.0005_periodic_tasks").create_schedule(
        django_apps, None
    )
    rows = {t.name: t for t in PeriodicTask.objects.filter(name__in=[
        "expire-holds", "retry-confirmations", "snapshot-metrics", "run-invariant-checks",
        "process-refunds", "prepare-charts", "open-runs", "cleanup-logs"])}  # fmt: skip
    assert len(rows) == 8
    every = {n: (t.interval.every, t.interval.period) for n, t in rows.items() if t.interval}
    assert every == {
        "expire-holds": (30, "seconds"), "retry-confirmations": (60, "seconds"),
        "snapshot-metrics": (15, "seconds"), "run-invariant-checks": (60, "seconds"),
        "process-refunds": (2, "minutes"), "prepare-charts": (5, "minutes"), "open-runs": (10, "minutes"),
    }  # fmt: skip
    cron = rows["cleanup-logs"].crontab
    assert (cron.minute, cron.hour, str(cron.timezone)) == ("30", "2", "Asia/Kolkata")
    assert (
        rows["expire-holds"].task == "booking.expire_holds"
        and rows["expire-holds"].queue == "critical"
    )
    assert all(t.enabled for t in rows.values())


def test_schedule_migration_is_idempotent() -> None:
    migration = importlib.import_module("apps.core.migrations.0005_periodic_tasks")
    migration.create_schedule(django_apps, None)
    before = PeriodicTask.objects.count()
    migration.create_schedule(django_apps, None)
    migration.create_schedule(django_apps, None)
    assert before >= 8
    assert PeriodicTask.objects.count() == before


def test_every_task_has_a_route_and_a_queue() -> None:
    from config.celery import app

    app.loader.import_default_modules()
    ours = {
        n: t
        for n, t in app.tasks.items()
        if n.split(".")[0] in {"booking", "waitlist", "payments", "inventory", "monitoring"}
    }
    assert {
        "booking.expire_holds",
        "waitlist.promote",
        "payments.process_refund",
        "monitoring.cleanup_logs",
    } <= set(ours)
    routes = settings.CELERY_TASK_ROUTES
    for name, task in ours.items():
        assert name in routes, name
        assert routes[name]["queue"] == task.queue, name
    assert settings.CELERY_TASK_ACKS_LATE and settings.CELERY_TASK_REJECT_ON_WORKER_LOST
    assert settings.CELERY_WORKER_PREFETCH_MULTIPLIER == 1
    assert (expire_holds.soft_time_limit, expire_holds.time_limit) == (20, 30)  # critical
    from apps.waitlist.tasks import promote_waitlist

    assert (promote_waitlist.soft_time_limit, promote_waitlist.time_limit) == (20, 30)


# --- overlapping-run lock ----------------------------------------------------------------------------------
def test_task_is_skipped_while_its_lock_is_held() -> None:
    redis = get_redis_connection("default")
    redis.set(tasklock.lock_key("booking.expire_holds"), "someone-else", ex=60)
    assert expire_holds.apply().get() == {"skipped": "locked"}
    assert (
        redis.get(tasklock.lock_key("booking.expire_holds")) == b"someone-else"
    )  # not released by us
    redis.delete(tasklock.lock_key("booking.expire_holds"))
    assert expire_holds.apply().get() == {"expired": 0, "seats_freed": 0}
    assert not redis.exists(tasklock.lock_key("booking.expire_holds"))  # released afterwards


def test_overlapping_runs_in_two_threads_only_one_executes() -> None:
    inside, proceed = threading.Event(), threading.Event()
    calls: list[str] = []

    @single_instance("test.overlap")
    def job() -> str:
        calls.append("run")
        inside.set()
        proceed.wait(10)
        return "done"

    results: list[Any] = []
    first = threading.Thread(target=lambda: results.append(job()))
    first.start()
    assert inside.wait(10)
    second = job()  # the first run is still inside
    proceed.set()
    first.join()
    assert second == {"skipped": "locked"} and results == ["done"] and calls == ["run"]
    assert job() == "done"  # the lock was released: next run goes ahead


def test_lock_failure_does_not_block_the_task(monkeypatch: Any) -> None:
    from redis.exceptions import RedisError

    def broken(alias: str) -> Any:
        raise RedisError("down")

    monkeypatch.setattr(tasklock, "get_redis_connection", broken)
    assert single_instance("test.x")(lambda: "ran")() == "ran"


# --- other jobs ------------------------------------------------------------------------------------------------------
def test_process_refunds_retries_only_pending_refunds_older_than_a_minute(world: Any) -> None:
    h1, h2 = hold(world, 0, [world.seats[0]]), hold(world, 1, [world.seats[1]])
    old = Payment.objects.create(
        hold_id=h1.hold.hold_id,
        amount="100.00",
        method="UPI",
        status="SUCCESS",
        gateway_txn_ref="pay_old",
        completed_at=timezone.now() - timedelta(minutes=5),
    )
    fresh = Payment.objects.create(
        hold_id=h2.hold.hold_id,
        amount="100.00",
        method="UPI",
        status="SUCCESS",
        gateway_txn_ref="pay_new",
        completed_at=timezone.now(),
    )
    r_old = Refund.objects.create(
        payment=old,
        cancellation=None,
        cancellation_charge=0,
        refund_amount="100.00",
        status="PENDING",
        reason="T",
    )
    r_new = Refund.objects.create(
        payment=fresh,
        cancellation=None,
        cancellation_charge=0,
        refund_amount="100.00",
        status="PENDING",
        reason="T",
    )
    assert process_refunds.apply().get() == {"processed": 1, "failed": 0}
    assert (
        Refund.objects.get(pk=r_old.pk).status == "PROCESSED"
        and Refund.objects.get(pk=r_new.pk).status == "PENDING"
    )
    assert Payment.objects.get(pk=old.pk).status == "REFUNDED"


def test_retry_confirmations_confirms_a_succeeded_but_unconfirmed_payment(world: Any) -> None:
    h = hold(world, 0, [world.seats[0]])
    p = pay(h.hold.hold_id, h.fare_quote["total"])
    Payment.objects.filter(pk=p.pk).update(completed_at=timezone.now() - timedelta(minutes=2))
    assert Booking.objects.count() == 0
    assert retry_confirmations.apply().get() == {"confirmed": 1, "errors": 0}
    booking = Booking.objects.get()
    assert (
        booking.booking_status == "CONFIRMED"
        and Payment.objects.get(pk=p.pk).booking_id == booking.pnr
    )
    assert retry_confirmations.apply().get() == {"confirmed": 0, "errors": 0}


def test_open_runs_and_prepare_charts_tasks(world: Any) -> None:
    far = create_run("99003", timezone.localdate() + timedelta(days=30))
    TrainRun.objects.filter(pk=far.pk).update(booking_opens_at=timezone.now() - timedelta(hours=1))
    assert far.run_status == "SCHEDULED"
    assert open_runs.apply().get() == [far.run_id]
    assert TrainRun.objects.get(pk=far.pk).run_status == "OPEN"
    assert open_runs.apply().get() == []  # nothing left to open
    assert prepare_charts.apply().get() == []  # no run departs within 4 hours


def test_invariant_job_records_each_violation_once(world: Any) -> None:
    assert run_invariant_checks.apply().get() == {"found": 0, "new": 0}
    h = hold(world, 0, [world.seats[0]])
    expire_now(h.hold.hold_id, seconds_ago=60)  # expired > 5 s ago but never released: ORPHAN_HOLD
    assert run_invariant_checks.apply().get() == {"found": 1, "new": 1}
    violation = InvariantViolation.objects.get()
    assert (
        violation.invariant_code == "ORPHAN_HOLD"
        and not violation.resolved
        and violation.run_id == world.run.run_id
    )
    assert run_invariant_checks.apply().get() == {"found": 1, "new": 0}  # deduplicated
    expire_holds.apply().get()  # the expiry job repairs it
    assert run_invariant_checks.apply().get() == {"found": 0, "new": 0}


def test_snapshot_metrics_summarises_recent_transactions(world: Any) -> None:
    hold(world, 0, [world.seats[0]])
    hold(world, 1, [world.seats[1]])
    with pytest.raises(Exception):  # noqa: B017 - a failing hold = one ABORTED transaction
        hold(world, 2, [world.seats[0]])
    result = snapshot_metrics.apply().get()
    snap = MetricsSnapshot.objects.get(pk=result["snapshot_id"])
    assert (snap.commits, snap.aborts, snap.deadlocks) == (2, 1, 0)
    assert snap.throughput_tps == Decimal("0.13")  # 2 commits / 15 s
    assert snap.active_holds == 2 and snap.queue_depth == 0
    assert snap.latency_p50_ms is not None and snap.latency_p99_ms >= snap.latency_p50_ms
    assert snap.avg_lock_wait_ms is not None and snap.active_threads >= 1
    quiet = monitoring_services.snapshot_metrics(now=timezone.now() + timedelta(hours=1))
    assert (quiet.commits, quiet.throughput_tps, quiet.latency_p50_ms) == (0, Decimal("0.00"), None)


def test_cleanup_logs_deletes_only_old_lock_events(world: Any, monkeypatch: Any) -> None:
    txn = TransactionLog.objects.using("log").create(
        txn_id="00000000-0000-0000-0000-000000000001",
        txn_type="HOLD",
        lock_strategy="FINE_GRAINED",
        isolation_level="READ_COMMITTED",
        status="COMMITTED",
    )
    old_at, new_at = timezone.now() - timedelta(days=20), timezone.now() - timedelta(days=1)
    for i in range(5):
        LockEvent.objects.create(
            txn_id=txn.txn_id, resource_key=f"seat:{i}:seg:1", event_type="REQUEST", event_at=old_at
        )
    LockEvent.objects.create(
        txn_id=txn.txn_id, resource_key="seat:9:seg:1", event_type="REQUEST", event_at=new_at
    )
    monkeypatch.setattr(monitoring_services, "DELETE_BATCH", 2)  # forces three loop rounds
    assert cleanup_logs.apply().get() == 5
    assert LockEvent.objects.count() == 1 and LockEvent.objects.get().event_at == new_at
    assert cleanup_logs.apply().get() == 0


# --- structured logs -----------------------------------------------------------------------------------------------------
def test_tasks_log_name_id_duration_and_result_counts(caplog: Any) -> None:
    caplog.set_level(logging.INFO, logger="celery.tasks")
    expire_holds.apply().get()
    records = [
        r
        for r in caplog.records
        if r.name == "celery.tasks" and getattr(r, "task", "") == "booking.expire_holds"
    ]
    assert len(records) == 1
    r = records[0]
    assert r.getMessage() == "task finished" and r.state == "SUCCESS"  # type: ignore[attr-defined]
    assert r.task_id and r.duration_ms is not None and r.duration_ms >= 0  # type: ignore[attr-defined]
    assert r.result == {"expired": 0, "seats_freed": 0}  # type: ignore[attr-defined]


def test_summarize_result_shapes() -> None:
    from apps.core.celery_logging import summarize

    assert (
        summarize(3) == {"count": 3}
        and summarize([1, 2]) == {"count": 2}
        and summarize(True) == {"ok": True}
    )
    assert summarize({"a": 1, "b": [1], "c": "x"}) == {"a": 1, "c": "x"} and summarize(None) == {}


_ = expire_module
