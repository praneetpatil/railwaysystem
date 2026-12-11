# ruff: noqa: E501, F811
"""Module 13 tests: the OPS monitoring API."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.booking.models import SeatHold
from apps.booking.tests.test_confirm import pay  # noqa: F401
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    hold,
    world,
)
from apps.concurrency.config import set_active_config
from apps.monitoring import alerts, services
from apps.monitoring.models import Alert, InvariantViolation, MetricsSnapshot
from apps.waitlist.tests.test_cancel_promote import block_others, wl_booking  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])
BASE = "/api/v1/monitoring"


@pytest.fixture(autouse=True)
def clean_monitoring() -> Any:
    yield
    Alert.objects.all().delete()
    MetricsSnapshot.objects.all().delete()
    InvariantViolation.objects.all().delete()


def user(role: str, email: str) -> User:
    return User.objects.create_user(
        email, "Kv7rail-Ticket", full_name=role, mobile="9876543210", gender="M", role_code=role
    )


def client(u: User | None) -> APIClient:
    c = APIClient()
    if u is not None:
        c.force_authenticate(u)
    return c


def test_only_ops_and_admin_may_use_the_api(world: Any) -> None:
    alert = alerts.raise_alert("WARNING", "SYSTEM", "x", "x")
    assert alert is not None
    endpoints = [
        ("get", f"{BASE}/summary/"), ("get", f"{BASE}/alerts/"), ("post", f"{BASE}/alerts/{alert.pk}/ack/"),
        ("get", f"{BASE}/invariants/"), ("post", f"{BASE}/invariants/run/"), ("get", f"{BASE}/snapshots/"),
    ]  # fmt: skip
    passenger, ops, admin = world.users[0], user("OPS", "ops@m.test"), user("ADMIN", "adm@m.test")
    for method, url in endpoints:
        assert getattr(client(None), method)(url).status_code == 401, url
        assert getattr(client(passenger), method)(url).status_code == 403, url
        assert getattr(client(ops), method)(url).status_code == 200, url
    assert client(admin).get(f"{BASE}/summary/").status_code == 200


def test_summary(world: Any) -> None:
    ops = client(user("OPS", "ops@m.test"))
    empty = ops.get(f"{BASE}/summary/").json()
    assert empty["strategy"] == "FINE_GRAINED" and empty["isolation"] == "READ_COMMITTED"
    assert (
        empty["commits"],
        empty["aborts"],
        empty["abort_rate"],
        empty["deadlocks"],
        empty["latest_snapshot_id"],
    ) == (0, 0, 0.0, 0, None)

    set_active_config("OPTIMISTIC", "READ_COMMITTED")
    hold(world, 0, [world.seats[0]])
    hold(world, 1, [world.seats[1]])
    with pytest.raises(Exception):  # noqa: B017 - one aborted attempt
        hold(world, 2, [world.seats[0]])
    h = hold(world, 3, [world.seats[2]])
    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=1),
    )
    alerts.raise_alert("CRITICAL", "SYSTEM", "boom", "1")
    alerts.raise_alert("WARNING", "SYSTEM", "careful", "2")
    block_others(world, [])
    wl_booking(world, 4)
    snap = services.snapshot_metrics()

    d = ops.get(f"{BASE}/summary/").json()
    assert d["strategy"] == "OPTIMISTIC" and d["window_minutes"] == 15
    assert (d["commits"], d["aborts"]) == (3, 1) or d[
        "commits"
    ] >= 3  # holds + the waitlisted booking
    assert d["abort_rate"] == pytest.approx(d["aborts"] / (d["commits"] + d["aborts"]), abs=1e-3)
    assert d["active_holds"] == 2 and d["wl_backlog"] == 0 and d["open_violations"] == 0
    assert d["open_alerts"] == {"CRITICAL": 1, "WARNING": 1}
    assert d["latest_snapshot_id"] == snap.snapshot_id and d["throughput_tps"] > 0


def test_alert_list_and_acknowledge(world: Any) -> None:
    a1 = alerts.raise_alert("WARNING", "LATENCY", "slow", "a")
    a2 = alerts.raise_alert("CRITICAL", "INVARIANT", "bad", "b")
    assert a1 and a2
    ops_user = user("OPS", "ops@m.test")
    ops = client(ops_user)
    everything = ops.get(f"{BASE}/alerts/").json()
    assert everything["count"] == 2 and [r["alert_id"] for r in everything["results"]] == [
        a2.pk,
        a1.pk,
    ]  # newest first
    assert (
        everything["results"][0]["severity"] == "CRITICAL"
        and everything["results"][0]["acknowledged_at"] is None
    )

    acked = ops.post(f"{BASE}/alerts/{a1.pk}/ack/")
    assert acked.status_code == 200
    body = acked.json()
    assert body["acknowledged_by_email"] == "ops@m.test" and body["acknowledged_at"] is not None
    first_time = Alert.objects.get(pk=a1.pk).acknowledged_at
    again = client(user("ADMIN", "adm@m.test")).post(f"{BASE}/alerts/{a1.pk}/ack/")
    assert (
        again.status_code == 200 and again.json()["acknowledged_by_email"] == "ops@m.test"
    )  # idempotent: first acknowledger kept
    assert Alert.objects.get(pk=a1.pk).acknowledged_at == first_time

    open_only = ops.get(f"{BASE}/alerts/", {"open": "true"}).json()
    assert [r["alert_id"] for r in open_only["results"]] == [a2.pk] and open_only["count"] == 1
    assert ops.post(f"{BASE}/alerts/999999/ack/").status_code == 404
    assert ops.get(f"{BASE}/alerts/", {"open": "false"}).json()["count"] == 2


def test_invariant_list_and_run(world: Any) -> None:
    ops = client(user("OPS", "ops@m.test"))
    clean = ops.post(f"{BASE}/invariants/run/").json()
    assert clean == {"found": 0, "new": 0, "alerts": 0, "resolved": 0}
    from apps.inventory.models import ClassAvailability

    ClassAvailability.objects.filter(run_id=world.run.run_id).update(
        total_seats=7
    )  # a deliberate inconsistency
    run = ops.post(f"{BASE}/invariants/run/").json()
    assert run == {"found": 1, "new": 1, "alerts": 1, "resolved": 0}
    listing = ops.get(f"{BASE}/invariants/", {"open": "true"}).json()
    assert listing["count"] == 1
    v = listing["results"][0]
    assert (
        v["invariant_code"] == "CAPACITY_MISMATCH"
        and v["run_id"] == world.run.run_id
        and v["resolved"] is False
    )
    assert v["details"]["total_seats"] == 7
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(total_seats=144)
    assert ops.post(f"{BASE}/invariants/run/").json() == {
        "found": 0,
        "new": 0,
        "alerts": 0,
        "resolved": 1,
    }
    assert ops.get(f"{BASE}/invariants/", {"open": "true"}).json()["count"] == 0
    assert ops.get(f"{BASE}/invariants/").json()["count"] == 1  # history is kept


def test_snapshots_since(world: Any) -> None:
    now = timezone.now()
    for i, age in enumerate((40, 20, 10, 5)):  # minutes ago
        MetricsSnapshot.objects.create(
            captured_at=now - timedelta(minutes=age), throughput_tps=Decimal(i), commits=i
        )
    ops = client(user("OPS", "ops@m.test"))
    default = ops.get(f"{BASE}/snapshots/").json()  # last 15 minutes
    assert [s["commits"] for s in default] == [2, 3]
    since = (now - timedelta(minutes=30)).isoformat()
    rows = ops.get(f"{BASE}/snapshots/", {"since": since}).json()
    assert [s["commits"] for s in rows] == [1, 2, 3]  # oldest first, ready for a chart
    assert set(rows[0]) >= {
        "captured_at",
        "throughput_tps",
        "latency_p95_ms",
        "active_holds",
        "queue_depth",
        "deadlocks",
    }
    assert ops.get(f"{BASE}/snapshots/", {"since": "not-a-date"}).status_code == 400
    assert (
        ops.get(f"{BASE}/snapshots/", {"since": (now + timedelta(hours=1)).isoformat()}).json()
        == []
    )
