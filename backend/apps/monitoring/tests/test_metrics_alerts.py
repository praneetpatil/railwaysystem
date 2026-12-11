# ruff: noqa: E501, F811
"""Module 13 tests: Prometheus metrics, /metrics access, alert rules."""

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone
from prometheus_client import REGISTRY

from apps.booking.models import BookingPassenger
from apps.booking.tests.test_confirm import pay  # noqa: F401
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    hold,
    world,
)
from apps.concurrency.config import set_active_config
from apps.concurrency.errors import DeadlockVictim, VersionConflict
from apps.concurrency.models import DeadlockEvent, TransactionLog
from apps.concurrency.txn import run_txn
from apps.core.exceptions import NoSeatsAvailable, SeatTaken
from apps.inventory.models import ClassAvailability
from apps.monitoring import alerts, services
from apps.monitoring.models import Alert, MetricsSnapshot
from apps.monitoring.tasks import evaluate_alerts
from apps.waitlist.models import Cancellation, PromotionHistory
from apps.waitlist.tests.test_cancel_promote import (
    block_others,
    wl_booking,
)  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])

INFRA = Path(__file__).resolve().parents[4] / "infra"
CUSTOM_NAMES = [
    "rail_hold_total", "rail_booking_total", "rail_txn_abort_total", "rail_deadlock_total",
    "rail_txn_retry_total", "rail_invariant_violation_total", "rail_hold_latency_seconds_bucket",
    "rail_booking_latency_seconds_bucket", "rail_lock_wait_seconds_bucket", "rail_active_holds",
    "rail_expired_active_holds", "rail_wl_backlog", "rail_ws_connections", "rail_active_strategy",
]  # fmt: skip


@pytest.fixture(autouse=True)
def clean_monitoring() -> Any:
    yield
    Alert.objects.all().delete()
    MetricsSnapshot.objects.all().delete()


def sample(name: str, labels: dict[str, str] | None = None) -> float:
    return REGISTRY.get_sample_value(name, labels or {}) or 0.0


# --- /metrics ---------------------------------------------------------------------------------------
def test_metrics_endpoint_exposes_every_custom_metric(world: Any) -> None:
    resp = Client().get("/metrics")
    assert resp.status_code == 200
    body = resp.content.decode()
    missing = [n for n in CUSTOM_NAMES if n not in body]
    assert not missing, missing
    assert (
        'rail_hold_total{result="created"}' in body
        and 'rail_txn_abort_total{reason="DEADLOCK_VICTIM",strategy="OPTIMISTIC"}' in body
    )
    assert (
        "django_http_requests_total_by_method_total" in body or "django_http" in body
    )  # django-prometheus is still there


def test_metrics_ip_allow_list(settings: Any) -> None:
    settings.METRICS_ALLOWED_IPS = ["10.0.0.0/8", "192.168.1.5"]
    assert Client(REMOTE_ADDR="8.8.8.8").get("/metrics").status_code == 403
    assert Client(REMOTE_ADDR="127.0.0.1").get("/metrics").status_code == 403
    assert Client(REMOTE_ADDR="10.20.30.40").get("/metrics").status_code == 200
    assert Client(REMOTE_ADDR="192.168.1.5").get("/metrics").status_code == 200
    assert Client(REMOTE_ADDR="not-an-ip").get("/metrics").status_code == 403
    settings.METRICS_ALLOWED_IPS = []
    assert Client(REMOTE_ADDR="8.8.8.8").get("/metrics").status_code == 200


# --- counters and histograms -----------------------------------------------------------------------------
def test_hold_and_booking_counters(world: Any) -> None:
    created = sample("rail_hold_total", {"result": "created"})
    taken = sample("rail_hold_total", {"result": "seat_taken"})
    replayed = sample("rail_hold_total", {"result": "replayed"})
    latency = sample("rail_hold_latency_seconds_count", {"strategy": "FINE_GRAINED"})
    booked = sample("rail_booking_total", {"status": "CONFIRMED"})
    lock_waits = sample("rail_lock_wait_seconds_count")
    key = uuid.uuid4()
    h = hold(world, 0, [world.seats[0]], idempotency_key=key)
    hold(world, 0, [world.seats[0]], idempotency_key=key)  # replay
    with pytest.raises(SeatTaken):
        hold(world, 1, [world.seats[0]])
    assert sample("rail_hold_total", {"result": "created"}) - created == 1
    assert sample("rail_hold_total", {"result": "seat_taken"}) - taken == 1
    assert sample("rail_hold_total", {"result": "replayed"}) - replayed == 1
    assert (
        sample("rail_hold_latency_seconds_count", {"strategy": "FINE_GRAINED"}) - latency == 2
    )  # created + failed
    assert (
        sample("rail_lock_wait_seconds_count") - lock_waits >= 1
    )  # FOR UPDATE statements were timed
    assert sample("rail_txn_abort_total", {"reason": "NO_SEATS", "strategy": "FINE_GRAINED"}) >= 1

    from apps.booking.services import confirm_booking

    p = pay(h.hold.hold_id, h.fare_quote["total"])
    confirm_booking(h.hold.hold_id, p.payment_id)
    confirm_booking(h.hold.hold_id, p.payment_id)  # idempotent replay is not counted twice
    assert sample("rail_booking_total", {"status": "CONFIRMED"}) - booked == 1
    assert sample("rail_booking_latency_seconds_count") >= 1


def test_no_seats_and_waitlist_counters(world: Any) -> None:
    no_seats = sample("rail_hold_total", {"result": "no_seats"})
    regret = sample("rail_booking_total", {"status": "REGRET"})
    rac = sample("rail_booking_total", {"status": "RAC"})
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=1, wl_limit=1)
    with pytest.raises(NoSeatsAvailable):
        hold(world, 0, None, n=1)
    wl_booking(world, 1)  # RAC 1
    wl_booking(world, 2)  # WL 1
    with pytest.raises(NoSeatsAvailable):
        wl_booking(world, 3)
    assert sample("rail_hold_total", {"result": "no_seats"}) - no_seats == 1
    assert sample("rail_booking_total", {"status": "REGRET"}) - regret == 1
    assert sample("rail_booking_total", {"status": "RAC"}) - rac == 1


def test_retry_abort_and_deadlock_counters(world: Any) -> None:
    retries = sample("rail_txn_retry_total", {"strategy": "FINE_GRAINED"})
    aborts = sample(
        "rail_txn_abort_total", {"reason": "VERSION_CONFLICT", "strategy": "FINE_GRAINED"}
    )
    app_deadlocks = sample("rail_deadlock_total", {"source": "APP_WAIT_FOR_GRAPH"})

    def always_conflicts(ctx: Any) -> None:
        raise VersionConflict("x")

    with pytest.raises(Exception):  # noqa: B017 - TooMuchContention after 2 retries
        run_txn("HOLD", always_conflicts, max_retries=2)
    assert sample("rail_txn_retry_total", {"strategy": "FINE_GRAINED"}) - retries == 2
    assert (
        sample("rail_txn_abort_total", {"reason": "VERSION_CONFLICT", "strategy": "FINE_GRAINED"})
        - aborts
        == 1
    )

    def victim_once(ctx: Any) -> int:
        if ctx.attempt == 0:
            raise DeadlockVictim([str(ctx.txn_id), str(uuid.uuid4())], ["a", "b"])
        return 1

    assert run_txn("PROMOTE", victim_once) == 1
    assert sample("rail_deadlock_total", {"source": "APP_WAIT_FOR_GRAPH"}) - app_deadlocks == 1


def test_gauges_are_refreshed_by_the_snapshot_job(world: Any) -> None:
    hold(world, 0, [world.seats[0]])
    h2 = hold(world, 1, [world.seats[1]])
    SeatHold_expire(h2.hold.hold_id)
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=0)
    wl_booking(world, 2)
    wl_booking(world, 3)
    set_active_config("OPTIMISTIC", "SERIALIZABLE")
    services.snapshot_metrics()
    assert sample("rail_active_holds") == 1  # the second hold has expired
    assert sample("rail_expired_active_holds") == 1
    assert (
        sample("rail_wl_backlog", {"class": "SL"}) == 2
        and sample("rail_wl_backlog", {"class": "3A"}) == 0
    )
    assert (
        sample("rail_active_strategy", {"strategy": "OPTIMISTIC", "isolation": "SERIALIZABLE"}) == 1
    )
    assert (
        sample("rail_active_strategy", {"strategy": "FINE_GRAINED", "isolation": "READ_COMMITTED"})
        == 0
    )
    assert sample("rail_ws_connections") >= 0


def SeatHold_expire(hold_id: int) -> None:
    from apps.booking.models import SeatHold

    SeatHold.objects.filter(pk=hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=30),
    )


# --- alert rules --------------------------------------------------------------------------------------------
def test_alert_creation_is_deduplicated_until_acknowledged() -> None:
    first = alerts.raise_alert("WARNING", "SYSTEM", "disk almost full", "disk")
    assert (
        first is not None
        and alerts.raise_alert("WARNING", "SYSTEM", "disk almost full", "disk") is None
    )
    assert alerts.raise_alert("WARNING", "SYSTEM", "disk almost full", "other-ref") is not None
    Alert.objects.filter(pk=first.pk).update(acknowledged_at=timezone.now())
    assert alerts.raise_alert("WARNING", "SYSTEM", "disk almost full", "disk") is not None


def test_deadlock_rule_fires_above_five_per_minute() -> None:
    now = timezone.now()
    for _ in range(5):
        DeadlockEvent.objects.create(
            detected_by="POSTGRES",
            cycle_txns=["a"],
            victim_txn_id=uuid.uuid4(),
            detected_at=now - timedelta(seconds=10),
        )
    assert alerts.evaluate_alert_rules(now) == []  # exactly 5 is not "more than 5"
    DeadlockEvent.objects.create(
        detected_by="POSTGRES",
        cycle_txns=["a"],
        victim_txn_id=uuid.uuid4(),
        detected_at=now - timedelta(seconds=5),
    )
    raised = alerts.evaluate_alert_rules(now)
    assert [(a.source, a.severity) for a in raised] == [
        ("DEADLOCK", "WARNING")
    ] and "6 deadlocks" in raised[0].message
    assert alerts.evaluate_alert_rules(now) == []  # still open: not raised twice
    DeadlockEvent.objects.all().delete()


def log_hold(ended_ago_s: int, latency_ms: int, now: Any) -> None:
    ended = now - timedelta(seconds=ended_ago_s)
    TransactionLog.objects.using("log").create(
        txn_id=uuid.uuid4(), txn_type="HOLD", lock_strategy="FINE_GRAINED", isolation_level="READ_COMMITTED",
        status="COMMITTED", started_at=ended - timedelta(milliseconds=latency_ms), ended_at=ended,
    )  # fmt: skip


def test_latency_rule_needs_five_slow_minutes(world: Any) -> None:
    now = timezone.now()
    for minute in range(4):  # only four slow minutes so far
        for second in (10, 30):
            log_hold(minute * 60 + second, 800, now)
    assert alerts.evaluate_alert_rules(now) == []
    for second in (250, 280):  # the fifth minute is fast: p95 of that slice is below 500 ms
        log_hold(second, 100, now)
    assert alerts.evaluate_alert_rules(now) == []
    TransactionLog.objects.using("log").filter(
        txn_type="HOLD", ended_at__lt=now - timedelta(seconds=240)
    ).delete()
    for second in (250, 280):  # now the fifth minute is slow too
        log_hold(second, 800, now)
    raised = alerts.evaluate_alert_rules(now)
    assert [(a.source, a.severity) for a in raised] == [
        ("LATENCY", "WARNING")
    ] and "500 ms" in raised[0].message


def test_stuck_hold_rule(world: Any) -> None:
    h = hold(world, 0, [world.seats[0]])
    assert alerts.evaluate_alert_rules() == []
    SeatHold_expire(h.hold.hold_id)
    assert alerts.evaluate_alert_rules() == []  # 30 s ago: inside the 45 s grace
    from apps.booking.models import SeatHold

    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        expires_at=timezone.now() - timedelta(seconds=90)
    )
    raised = alerts.evaluate_alert_rules()
    assert [(a.source, a.message) for a in raised] == [
        ("HOLD_STUCK", "1 expired hold(s) are still ACTIVE")
    ]


def test_waitlist_backlog_rule(world: Any, settings: Any) -> None:
    settings.WL_BACKLOG_GROWTH = 2
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=0)
    bookings = [wl_booking(world, u) for u in range(4)]
    raised = alerts.evaluate_alert_rules()
    assert [a.source for a in raised] == ["QUEUE_BACKLOG"] and "grew by 4" in raised[0].message
    Alert.objects.all().update(acknowledged_at=timezone.now())
    ghost = BookingPassenger.objects.create(
        booking=bookings[0],
        pax_seq=9,
        name="x",
        age=30,
        gender="M",
        booking_status="RAC",
        current_status="CAN",
        fare=1,
    )
    cancellation = Cancellation.objects.create(
        booking=bookings[0], passenger=ghost, cancelled_by=world.users[0], status_before="CNF"
    )
    for passenger in BookingPassenger.objects.filter(booking__in=bookings[:2], pax_seq=1):
        PromotionHistory.objects.create(
            cancellation=cancellation,
            passenger=passenger,
            from_status="WL",
            from_position=1,
            to_status="RAC",
        )
    assert alerts.evaluate_alert_rules() == []  # 4 joined - 2 promoted = 2, not more than 2


def test_evaluate_alerts_task(world: Any) -> None:
    now = timezone.now()
    for _ in range(6):
        DeadlockEvent.objects.create(
            detected_by="POSTGRES", cycle_txns=["a"], victim_txn_id=uuid.uuid4(), detected_at=now
        )
    assert evaluate_alerts.apply().result == 1
    assert evaluate_alerts.apply().result == 0
    DeadlockEvent.objects.all().delete()


# --- infra files ---------------------------------------------------------------------------------------------
def test_grafana_dashboard_and_prometheus_rules_cover_the_required_panels() -> None:
    dash = json.loads((INFRA / "grafana/dashboards/railway.json").read_text())
    text = json.dumps(dash)
    titles = " ".join(p["title"] for p in dash["panels"])
    for expected in (
        "Throughput",
        "latency p50",
        "Aborts by reason",
        "Deadlocks",
        "retries",
        "Active holds",
        "Waitlist backlog",
        "Invariant violations (must stay 0)",
        "Active strategy",
    ):
        assert expected in titles, expected
    for metric in (
        "rail_hold_latency_seconds_bucket",
        "rail_txn_abort_total",
        "rail_deadlock_total",
        "rail_txn_retry_total",
        "rail_active_holds",
        "rail_wl_backlog",
        "rail_invariant_violation_total",
        "rail_active_strategy",
    ):
        assert metric in text, metric
    assert dash["refresh"] == "5s" and all(
        p["datasource"]["uid"] == "prometheus" for p in dash["panels"]
    )
    rules = (INFRA / "prometheus/alerts.yml").read_text()
    for name in (
        "HoldLatencyHigh",
        "DeadlocksHigh",
        "HoldsStuck",
        "WaitlistBacklogGrowing",
        "InvariantViolation",
    ):
        assert f"alert: {name}" in rules
    for path in (
        "prometheus/prometheus.yml",
        "grafana/provisioning/datasources/prometheus.yml",
        "grafana/provisioning/dashboards/dashboards.yml",
    ):
        assert (INFRA / path).is_file(), path
