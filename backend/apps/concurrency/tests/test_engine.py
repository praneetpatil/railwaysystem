# ruff: noqa: E501, F811
"""Module 7 tests: strategies x isolation levels, retries, deadlocks, wait-for graph, admin API."""

import os
import threading
import uuid
from typing import Any

import fakeredis
import pytest
from django.db import connection, connections, transaction
from django.db.models import F
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.booking.services import create_hold
from apps.booking.services import hold as hold_module
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    held_rows,
    hold,
    pax,
    run_in_threads,
    world,
)
from apps.concurrency.config import CONFIG_REDIS_KEY, get_active_config, set_active_config
from apps.concurrency.errors import DeadlockVictim, LockTimeout, VersionConflict
from apps.concurrency.models import AuditLog, DeadlockEvent, LockEvent, TransactionLog
from apps.concurrency.strategies import STRATEGIES
from apps.concurrency.txn import run_txn
from apps.concurrency.waitfor import AppLock, WaitForGraph, find_cycle
from apps.core.enums import Isolation, LockStrategy
from apps.core.exceptions import DomainError, SeatTaken, TooMuchContention
from apps.inventory.models import SeatSegmentInventory

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])

STRATEGY_NAMES = [s.value for s in LockStrategy]
ISOLATIONS = [i.value for i in Isolation]


def thread_count() -> int:
    """100 threads when PostgreSQL allows it, otherwise what the server can take.

    Each worker thread needs one connection (the autonomous log connection is shared through
    a 4-slot semaphore). Raise ``max_connections`` to 300 in postgresql.conf for the full 100.
    """
    if forced := os.environ.get("CC_TEST_THREADS"):
        return int(forced)
    with connection.cursor() as cur:
        cur.execute("SHOW max_connections")
        limit = int(cur.fetchone()[0])  # type: ignore[index]
        cur.execute("SELECT count(*) FROM pg_stat_activity")
        used = int(cur.fetchone()[0])  # type: ignore[index]
    return max(8, min(100, limit - used - 12))


def make_users(n: int) -> list[User]:
    return [
        User.objects.create_user(
            f"c{i}@cc.test", "Kv7rail-Ticket", full_name=f"C {i}", mobile="9876543210", gender="M"
        )
        for i in range(n)
    ]


def invariant_rows() -> int:
    with connection.cursor() as cur:
        cur.execute("SELECT count(*) FROM v_invariant_check")
        return int(cur.fetchone()[0])  # type: ignore[index]


# --- 4 strategies x 3 isolation levels: exactly one winner --------------------------------------
@pytest.mark.parametrize("isolation", ISOLATIONS)
@pytest.mark.parametrize("strategy", STRATEGY_NAMES)
def test_many_threads_one_seat_exactly_one_winner(
    world: Any, strategy: str, isolation: str, monkeypatch: Any
) -> None:
    monkeypatch.setattr(hold_module, "_acquire_keys", lambda *a, **k: [])  # reach PostgreSQL
    set_active_config(strategy, isolation)
    n = thread_count()
    users, seat = make_users(n), world.seats[10]
    results = run_in_threads(
        [
            lambda u=u: create_hold(
                u, run_id=world.run.run_id, from_station="HSA", to_station="HSD",
                class_code="SL", seat_ids=[seat], passengers=pax(1),
            )  # fmt: skip
            for u in users
        ]
    )
    wins = [r for r in results if not isinstance(r, Exception)]
    losses = [r for r in results if isinstance(r, Exception)]
    assert len(wins) == 1, (strategy, isolation, results)
    assert len(losses) == n - 1
    assert all(isinstance(e, (SeatTaken, TooMuchContention)) for e in losses), losses
    assert sum(isinstance(e, SeatTaken) for e in losses) >= n - 1 - 5  # nearly all clean SEAT_TAKEN

    rows = held_rows(world.run.run_id, seat)
    assert [r.status for r in rows] == ["HELD"] * 3
    assert {r.hold_id for r in rows} == {wins[0].hold.hold_id}
    log = TransactionLog.objects.using("log").filter(txn_type="HOLD")
    assert log.filter(status="COMMITTED").count() == 1
    assert log.filter(status="ABORTED").count() == n - 1
    assert not log.filter(status="BEGIN").exists()
    assert all(t.lock_strategy == strategy and t.isolation_level == isolation for t in log)
    assert invariant_rows() == 0


# --- optimistic retry, counted in transaction_log.retry_no ---------------------------------------
def test_optimistic_conflict_is_retried_and_counted(world: Any) -> None:
    set_active_config("OPTIMISTIC", "READ_COMMITTED")
    seat, run_id = world.seats[20], world.run.run_id

    def rival_bumps_version() -> None:
        try:
            SeatSegmentInventory.objects.filter(run_id=run_id, seat_id=seat).update(
                version=F("version") + 1
            )
        finally:
            connections.close_all()

    def fn(ctx: Any) -> int:
        strategy = STRATEGIES[ctx.strategy]
        rows = strategy.lock_segments(ctx, run_id, [seat], 1, 4)
        if ctx.attempt == 0:
            t = threading.Thread(target=rival_bumps_version)
            t.start()
            t.join()
        strategy.apply_update(ctx, rows, "BLOCKED")
        return int(ctx.attempt)

    assert run_txn("HOLD", fn) == 1
    row = TransactionLog.objects.using("log").get()
    assert row.status == "COMMITTED" and row.retry_no == 1 and row.lock_strategy == "OPTIMISTIC"
    rows = held_rows(run_id, seat)
    assert [r.status for r in rows] == ["BLOCKED"] * 3 and {r.version for r in rows} == {2}


def test_version_conflict_exhausts_into_too_much_contention(world: Any) -> None:
    def fn(ctx: Any) -> None:
        raise VersionConflict("always")

    with pytest.raises(TooMuchContention) as exc:
        run_txn("HOLD", fn, max_retries=2)
    assert exc.value.http_status == 503
    row = TransactionLog.objects.using("log").get()
    assert row.status == "ABORTED" and row.abort_reason == "VERSION_CONFLICT" and row.retry_no == 2


# --- real PostgreSQL deadlock -------------------------------------------------------------------------
def test_forced_deadlock_logged_and_victim_retried(world: Any) -> None:
    run_id = world.run.run_id
    seat_a, seat_b = world.seats[30], world.seats[31]
    barrier = threading.Barrier(2, timeout=20)

    def lock(seat: int) -> None:
        list(  # test-only helper: deliberately NOT going through the sorted-order strategy
            SeatSegmentInventory.objects.select_for_update().filter(
                run_id=run_id, seat_id=seat, segment_no=1
            )
        )

    def make(first: int, second: int) -> Any:
        def fn(ctx: Any) -> int:
            if ctx.attempt == 0:
                lock(first)
                barrier.wait()  # both hold their first lock -> opposite order deadlocks
                lock(second)
            else:
                lock(min(first, second))
                lock(max(first, second))
            return int(ctx.attempt)

        return fn

    def worker(fn: Any) -> int:
        try:
            return int(run_txn("HOLD", fn))
        finally:
            connections.close_all()

    results = run_in_threads(
        [lambda: worker(make(seat_a, seat_b)), lambda: worker(make(seat_b, seat_a))]
    )
    assert sorted(results) == [0, 1], results  # one finished first time, the victim on retry
    events = list(DeadlockEvent.objects.using("log").all())
    assert len(events) == 1
    assert events[0].detected_by == "POSTGRES" and events[0].victim_retried is True
    assert len(events[0].cycle_txns) >= 2
    log = TransactionLog.objects.using("log").all()
    assert sorted(t.retry_no for t in log) == [0, 1]
    assert {t.status for t in log} == {"COMMITTED"}


def test_app_deadlock_victim_is_logged_and_retried(world: Any) -> None:
    def fn(ctx: Any) -> int:
        if ctx.attempt == 0:
            other = str(uuid.uuid4())
            raise DeadlockVictim([str(ctx.txn_id), other], ["run:1", "run:2"])
        return int(ctx.attempt)

    assert run_txn("PROMOTE", fn) == 1
    ev = DeadlockEvent.objects.using("log").get()
    assert ev.detected_by == "APP_WAIT_FOR_GRAPH" and ev.victim_retried is True
    assert ev.cycle_resources == ["run:1", "run:2"]
    assert TransactionLog.objects.using("log").get().retry_no == 1


# --- lock timeout ----------------------------------------------------------------------------------------------
def test_lock_timeout_is_retried_then_reported(world: Any, settings: Any) -> None:
    settings.CC_LOCK_TIMEOUT = "300ms"
    set_active_config("FINE_GRAINED", "READ_COMMITTED")
    seat, run_id = world.seats[40], world.run.run_id
    locked, release = threading.Event(), threading.Event()

    def blocker() -> None:
        try:
            with transaction.atomic():
                list(
                    SeatSegmentInventory.objects.select_for_update().filter(
                        run_id=run_id, seat_id=seat
                    )
                )
                locked.set()
                release.wait(30)
        finally:
            connections.close_all()

    t = threading.Thread(target=blocker)
    t.start()
    assert locked.wait(10)
    try:
        with pytest.raises(TooMuchContention):
            hold(world, 0, [seat])
    finally:
        release.set()
        t.join()
    row = TransactionLog.objects.using("log").get(txn_type="HOLD")
    assert row.status == "ABORTED" and row.abort_reason == "LOCK_TIMEOUT" and row.retry_no == 3
    kinds = set(
        LockEvent.objects.using("log")
        .filter(txn_id=row.txn_id)
        .values_list("event_type", flat=True)
    )
    assert kinds == {"REQUEST", "TIMEOUT"}


# --- lock events --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("strategy", STRATEGY_NAMES)
def test_successful_hold_writes_request_granted_released(world: Any, strategy: str) -> None:
    set_active_config(strategy, "READ_COMMITTED")
    seat = world.seats[50]
    hold(world, 0, [seat])
    txn = TransactionLog.objects.using("log").get(txn_type="HOLD")
    events = LockEvent.objects.using("log").filter(txn_id=txn.txn_id)
    kinds = set(events.values_list("event_type", flat=True))
    if strategy == "OPTIMISTIC":
        assert kinds == set()  # no locks, nothing to log
        return
    assert kinds == {"REQUEST", "GRANTED", "RELEASED"}
    keys = set(events.values_list("resource_key", flat=True))
    if strategy == "GLOBAL":
        assert keys == {f"run:{world.run.run_id}"}
    else:
        assert {f"seat:{seat}:seg:{g}" for g in (1, 2, 3)} <= keys
    if strategy == "PESSIMISTIC_2PL":
        assert f"run:{world.run.run_id}" in keys
    assert all(e.wait_ms is not None for e in events.filter(event_type="GRANTED"))


# --- configuration -----------------------------------------------------------------------------------------------------
def test_config_defaults_set_and_audit(world: Any) -> None:
    from django_redis import get_redis_connection

    get_redis_connection("default").delete(CONFIG_REDIS_KEY)
    assert get_active_config().strategy == "FINE_GRAINED"
    assert get_active_config().isolation == "READ_COMMITTED"
    cfg = set_active_config("OPTIMISTIC", "SERIALIZABLE", world.users[0])
    assert (cfg.strategy, cfg.isolation) == ("OPTIMISTIC", "SERIALIZABLE")
    assert get_active_config() == cfg
    audit = AuditLog.objects.get(action="CONFIG_CHANGE")
    assert audit.actor_user_id == world.users[0].pk
    assert (
        audit.old_value["strategy"] == "FINE_GRAINED"
        and audit.new_value["strategy"] == "OPTIMISTIC"
    )


# --- wait-for graph -------------------------------------------------------------------------------------------------------
def graph() -> WaitForGraph:
    return WaitForGraph(fakeredis.FakeStrictRedis(server=fakeredis.FakeServer()))


def test_find_cycle() -> None:
    edges = {"a": ["b"], "b": ["c"], "c": ["a"], "d": ["a"]}
    assert find_cycle(edges, "a") == ["a", "b", "c"]
    assert find_cycle(edges, "d") is None  # d reaches a cycle but is not on it
    assert find_cycle({"a": ["b"], "b": []}, "a") is None


def test_three_cycle_victim_is_the_youngest() -> None:
    g = graph()
    for i, t in enumerate(("t1", "t2", "t3"), start=1):
        g.register(t, float(i))
        g.acquire(t, f"R{i}")
    g.begin_wait("t1", "R2")  # t1 -> t2
    g.begin_wait("t2", "R3")  # t2 -> t3
    with pytest.raises(DeadlockVictim) as exc:
        g.begin_wait("t3", "R1")  # t3 -> t1 closes the cycle; t3 is the youngest
    assert exc.value.cycle == ["t3", "t1", "t2"]
    assert exc.value.resources == ["R1", "R2", "R3"]


def test_when_the_closing_txn_is_not_youngest_the_youngest_is_flagged() -> None:
    g = graph()
    for i, t in enumerate(("t1", "t2", "t3"), start=1):
        g.register(t, float(i))
        g.acquire(t, f"R{i}")
    g.begin_wait("t2", "R3")
    g.begin_wait("t3", "R1")
    g.begin_wait("t1", "R2")  # t1 closes the cycle but t3 is youngest: nobody raises here
    with pytest.raises(DeadlockVictim):
        g.check_victim("t3")  # the victim aborts itself on its next poll
    g.check_victim("t1")
    g.check_victim("t2")  # others are not victims


def test_release_clears_edges_and_holders() -> None:
    g = graph()
    g.register("a", 1.0)
    g.acquire("a", "R1")
    g.begin_wait("a", "R2")
    assert g.release_all("a") == ["R1"]
    assert g._edges() == {} and not g.r.smembers("wfg:holders:R1")


def test_app_locks_two_threads_deadlock_one_victim_other_proceeds() -> None:
    server = fakeredis.FakeServer()

    def lock_for(txn: str) -> AppLock:
        lock = AppLock(WaitForGraph(fakeredis.FakeStrictRedis(server=server)))
        lock.graph.register(txn, 1.0 if txn == "A" else 2.0)
        return lock

    la, lb = lock_for("A"), lock_for("B")
    la.acquire("A", "R1")
    lb.acquire("B", "R2")
    outcome: dict[str, Any] = {}

    def run_a() -> None:
        la.acquire("A", "R2", timeout=10)  # waits for B
        outcome["A"] = "got R2"

    ta = threading.Thread(target=run_a)
    ta.start()
    import time

    time.sleep(0.2)  # A is now waiting for B
    with pytest.raises(DeadlockVictim) as exc:
        lb.acquire("B", "R1", timeout=10)  # B -> A -> B: B is youngest, so B is the victim
    assert set(exc.value.cycle) == {"A", "B"}
    lb.release_all("B")  # victim backs off; A can proceed
    ta.join(10)
    assert outcome == {"A": "got R2"}
    la.release_all("A")


def test_app_lock_timeout_and_reentrancy() -> None:
    server = fakeredis.FakeServer()
    one = AppLock(WaitForGraph(fakeredis.FakeStrictRedis(server=server)))
    two = AppLock(WaitForGraph(fakeredis.FakeStrictRedis(server=server)))
    one.acquire("x", "R")
    one.acquire("x", "R")  # re-entrant
    with pytest.raises(LockTimeout):
        two.acquire("y", "R", timeout=0.1)
    one.release_all("x")
    two.acquire("y", "R", timeout=0.1)


# --- admin API ---------------------------------------------------------------------------------------------------------------
def test_admin_api(world: Any) -> None:
    from apps.accounts.models import Role

    admin = User.objects.create_user(
        "adm@cc.test",
        "Kv7rail-Ticket",
        full_name="A",
        mobile="9876543210",
        gender="M",
        role_code="ADMIN",
    )
    ops = User.objects.create_user(
        "ops@cc.test",
        "Kv7rail-Ticket",
        full_name="O",
        mobile="9876543210",
        gender="M",
        role_code="OPS",
    )
    assert Role.objects.filter(role_code="OPS").exists()
    a, o, p, anon = APIClient(), APIClient(), APIClient(), APIClient()
    a.force_authenticate(admin)
    o.force_authenticate(ops)
    p.force_authenticate(world.users[0])

    assert anon.get("/api/v1/concurrency/config/").status_code == 401
    assert p.get("/api/v1/concurrency/config/").status_code == 403
    assert o.get("/api/v1/concurrency/config/").json() == {
        "strategy": "FINE_GRAINED", "isolation": "READ_COMMITTED",
    }  # fmt: skip
    assert (
        o.put(
            "/api/v1/concurrency/config/",
            {"strategy": "OPTIMISTIC", "isolation": "SERIALIZABLE"},
            format="json",
        ).status_code
        == 403
    )
    ok = a.put(
        "/api/v1/concurrency/config/",
        {"strategy": "OPTIMISTIC", "isolation": "SERIALIZABLE"},
        format="json",
    )
    assert ok.status_code == 200 and ok.json() == {
        "strategy": "OPTIMISTIC",
        "isolation": "SERIALIZABLE",
    }
    assert o.get("/api/v1/concurrency/config/").json()["strategy"] == "OPTIMISTIC"
    bad = a.put(
        "/api/v1/concurrency/config/",
        {"strategy": "NOPE", "isolation": "SERIALIZABLE"},
        format="json",
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "VALIDATION_ERROR"

    set_active_config("FINE_GRAINED", "READ_COMMITTED")
    hold(world, 1, [world.seats[60]])
    txn = TransactionLog.objects.using("log").get(txn_type="HOLD")
    events = o.get("/api/v1/concurrency/lock-events/", {"txn_id": str(txn.txn_id)}).json()
    assert events["count"] == 9 and {e["event_type"] for e in events["results"]} == {
        "REQUEST",
        "GRANTED",
        "RELEASED",
    }
    assert (
        o.get("/api/v1/concurrency/lock-events/", {"since": "2999-01-01T00:00:00Z"}).json()["count"]
        == 0
    )
    assert p.get("/api/v1/concurrency/lock-events/").status_code == 403

    DeadlockEvent.objects.create(
        detected_by="POSTGRES", cycle_txns=["pid:1", "pid:2"], victim_txn_id=uuid.uuid4()
    )
    deadlocks = o.get("/api/v1/concurrency/deadlocks/").json()
    assert deadlocks["count"] == 1 and deadlocks["results"][0]["detected_by"] == "POSTGRES"
    waits = o.get("/api/v1/concurrency/live-waits/")
    assert waits.status_code == 200 and isinstance(waits.json(), list)


_ = DomainError
