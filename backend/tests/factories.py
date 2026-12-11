"""factory_boy factories and scenario builders for the whole domain.

The ``rail`` tables are unmanaged and some rows are only ever created by services (holds,
bookings, seat inventory). So there are two layers here:

* **Factories** for models that are plain rows (users, stations, trains, routes, payments,
  alerts, metric snapshots, ...). They respect FKs and the composite keys of the schema.
* **Builders** (:func:`make_open_run`, :func:`make_hold`, :func:`make_booking`) that go through the
  real services, so the derived rows (segments, seats, inventory, bookings, passengers) are exactly
  what production code creates.

Everything committed by these helpers must be removed with :func:`purge_world`
(unmanaged tables are not flushed between tests).
"""

import itertools
import uuid
from datetime import date, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import factory
from django.db import connection
from django.utils import timezone
from factory.django import DjangoModelFactory

from apps.accounts.models import User
from apps.booking.models import Booking, SeatHold
from apps.booking.services import confirm_booking, create_hold
from apps.catalog.models import (
    CoachType,
    Station,
    Train,
    TrainCoachComposition,
    TrainRoute,
    TrainRunningDay,
)
from apps.catalog.services import ensure_berth_layout
from apps.concurrency.models import AuditLog, DeadlockEvent, LockEvent
from apps.inventory.models import RunCoach, Seat
from apps.inventory.services import create_run, open_run
from apps.monitoring.models import Alert, InvariantViolation, LoadTestRun, MetricsSnapshot
from apps.payments.models import Payment

_seq = itertools.count(1)


# --- plain rows ---------------------------------------------------------------------------------
class UserFactory(DjangoModelFactory):  # type: ignore[misc]
    """A passenger (``User.objects.create_user`` so the password is hashed)."""

    class Meta:
        model = User

    email = factory.Sequence(lambda n: f"user{n}@factory.test")
    full_name = factory.Sequence(lambda n: f"Factory User {n}")
    mobile = "9876543210"
    gender = "M"
    password = "Kv7rail-Ticket"

    @classmethod
    def _create(cls, model_class: Any, *args: Any, **kwargs: Any) -> Any:
        email = kwargs.pop("email")
        password = kwargs.pop("password")
        return model_class.objects.create_user(email, password, **kwargs)


class StationFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = Station

    station_code = factory.Sequence(lambda n: f"F{n:03d}"[:5])
    station_name = factory.Sequence(lambda n: f"Factory Station {n}")
    city = factory.Sequence(lambda n: f"City {n}")
    state = "Karnataka"
    zone_code = "SWR"


class TrainFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = Train

    train_no = factory.Sequence(lambda n: f"{98000 + n}")
    train_name = factory.Sequence(lambda n: f"Factory Express {n}")
    train_type = "MAIL_EXPRESS"
    source = factory.SubFactory(StationFactory)
    dest = factory.SubFactory(StationFactory)


class TrainRouteFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = TrainRoute

    train = factory.SubFactory(TrainFactory)
    stop_seq = 1
    station = factory.SubFactory(StationFactory)
    distance_km = 0
    arrival_time = None
    departure_time = time(8, 0)


class TrainRunningDayFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = TrainRunningDay

    train = factory.SubFactory(TrainFactory)
    weekday = 1


class TrainCoachCompositionFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = TrainCoachComposition

    train = factory.SubFactory(TrainFactory)
    coach_label = "S1"
    position_no = 1

    @factory.lazy_attribute  # type: ignore[misc]
    def coach_type(self) -> CoachType:
        return CoachType.objects.get(travel_class_id="SL")


class PaymentFactory(DjangoModelFactory):  # type: ignore[misc]
    """A SUCCESS payment row for an existing hold (``hold=`` is required)."""

    class Meta:
        model = Payment

    amount = Decimal("500.00")
    method = "UPI"
    status = "SUCCESS"
    gateway_txn_ref = factory.LazyFunction(lambda: f"pay_{uuid.uuid4().hex[:20]}")


class AlertFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = Alert

    severity = "WARNING"
    source = "SYSTEM"
    message = factory.Sequence(lambda n: f"Factory alert {n}")


class InvariantViolationFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = InvariantViolation

    invariant_code = "ORPHAN_HOLD"
    details = factory.LazyFunction(lambda: {"factory": True})


class LoadTestRunFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = LoadTestRun

    scenario_name = "Factory scenario"
    lock_strategy = "FINE_GRAINED"
    isolation_level = "READ_COMMITTED"
    concurrent_users = 10
    total_requests = 100
    hold_ttl_sec = 600
    double_bookings = 0


class MetricsSnapshotFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = MetricsSnapshot

    throughput_tps = Decimal("12.50")
    latency_p95_ms = Decimal("80.00")
    commits = 10
    aborts = 1


class LockEventFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = LockEvent

    txn_id = factory.LazyFunction(uuid.uuid4)
    resource_key = "seat:1:1"
    event_type = "REQUEST"


class DeadlockEventFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = DeadlockEvent

    detected_by = "APP_WAIT_FOR_GRAPH"
    cycle_txns = factory.LazyFunction(lambda: [str(uuid.uuid4()), str(uuid.uuid4())])
    cycle_resources = ["seat:1:1", "seat:2:1"]
    victim_txn_id = factory.LazyFunction(uuid.uuid4)


class AuditLogFactory(DjangoModelFactory):  # type: ignore[misc]
    class Meta:
        model = AuditLog

    entity_type = "RUN"
    entity_id = "1"
    action = "FACTORY"


# --- scenario builders (through the real services) -----------------------------------------------
def make_users(n: int, prefix: str = "bulk") -> list[User]:
    """``n`` passengers in one INSERT (one shared password hash: hashing 200 passwords is slow)."""
    from django.contrib.auth.hashers import make_password

    from apps.accounts.models import Role

    role = Role.objects.get(role_code="PASSENGER")
    hashed = make_password("Kv7rail-Ticket")
    stamp = next(_seq)
    return User.objects.bulk_create(
        [
            User(
                email=f"{prefix}{stamp}_{i}@factory.test",
                username=f"{prefix}{stamp}_{i}",
                role=role,
                full_name=f"Bulk User {i}",
                mobile="9876543210",
                gender="M",
                password=hashed,
            )
            for i in range(n)
        ]
    )


def pax(n: int = 1, **kw: Any) -> list[dict[str, Any]]:
    """``n`` passenger dicts as the services expect them."""
    return [
        {"name": f"Pax {i}", "age": 30, "gender": "M", "berth_preference": "NONE", **kw}
        for i in range(n)
    ]


def make_open_run(
    train: Train | str | None = None,
    coaches: dict[str, int] | None = None,
    stations: int = 4,
    journey_date: date | None = None,
    users: int = 0,
) -> SimpleNamespace:
    """A train that stops at ``stations`` stations, with ``coaches`` (e.g. ``{"SL": 2}``) and an
    OPEN run with all seat-segment rows.

    Returns a namespace: ``run``, ``train``, ``stations`` (codes in order), ``seats`` (all seat
    ids, ordered), ``coaches`` (RunCoach rows) and ``users`` (``users`` passengers).
    Needs ``seed_demo`` to have run (fare rules, layouts, reference rows).
    """
    coaches = coaches or {"SL": 2}
    n = next(_seq)
    if isinstance(train, Train):
        tr = train
        codes = list(
            TrainRoute.objects.filter(train=tr)
            .order_by("stop_seq")
            .values_list("station_id", flat=True)
        )
    else:
        codes = [f"Z{n % 100:02d}{chr(65 + i)}" for i in range(stations)]
        for c in codes:
            StationFactory(station_code=c)
        tr = TrainFactory(train_no=train or f"{97000 + n}", source_id=codes[0], dest_id=codes[-1])
        for seq, code in enumerate(codes, start=1):
            TrainRouteFactory(
                train=tr,
                stop_seq=seq,
                station_id=code,
                distance_km=(seq - 1) * 100,
                arrival_time=None if seq == 1 else time(8 + seq, 0),
                departure_time=None if seq == len(codes) else time(8 + seq, 5),
            )
        for wd in range(1, 8):
            TrainRunningDayFactory(train=tr, weekday=wd)
        position = 0
        for class_code, count in coaches.items():
            ct = CoachType.objects.get(travel_class_id=class_code)
            ensure_berth_layout(ct)
            for i in range(count):
                position += 1
                TrainCoachCompositionFactory(
                    train=tr,
                    coach_label=f"{ct.coach_prefix}{i + 1}",
                    coach_type=ct,
                    position_no=position,
                )
    run = open_run(
        create_run(tr.train_no, journey_date or timezone.localdate() + timedelta(days=3)).run_id
    )
    return SimpleNamespace(
        run=run,
        train=tr,
        stations=codes,
        seats=list(
            Seat.objects.filter(run_coach__run=run)
            .order_by("run_coach_id", "berth_no")
            .values_list("seat_id", flat=True)
        ),
        coaches=list(RunCoach.objects.filter(run=run)),
        users=make_users(users) if users else [],
    )


def make_hold(
    world: SimpleNamespace,
    user: User,
    seats: list[int] | None = None,
    from_station: str | None = None,
    to_station: str | None = None,
    class_code: str = "SL",
    n: int = 1,
) -> SeatHold:
    """Hold ``seats`` (or ``n`` auto-allocated berths) for ``user`` between two stations."""
    params: dict[str, Any] = {
        "run_id": world.run.run_id,
        "from_station": from_station or world.stations[0],
        "to_station": to_station or world.stations[-1],
        "class_code": class_code,
        "passengers": pax(len(seats) if seats else n),
    }
    if seats:
        params["seat_ids"] = seats
    else:
        params["auto_allocate"] = True
    return create_hold(user, **params).hold


def make_booking(
    world: SimpleNamespace,
    user: User | None = None,
    from_station: str | None = None,
    to_station: str | None = None,
    pax_count: int = 2,
    class_code: str = "SL",
) -> Booking:
    """A CONFIRMED booking: hold, a SUCCESS payment for the quoted fare, then confirm."""
    user = user or (world.users[0] if world.users else UserFactory())
    result = create_hold(
        user,
        run_id=world.run.run_id,
        from_station=from_station or world.stations[0],
        to_station=to_station or world.stations[-1],
        class_code=class_code,
        passengers=pax(pax_count),
        auto_allocate=True,
    )
    payment = PaymentFactory(hold=result.hold, amount=result.fare_quote["total"])
    return confirm_booking(result.hold.hold_id, payment.payment_id)


def purge_world() -> None:
    """Remove everything the builders committed (the schema's unmanaged tables are not flushed)."""
    with connection.cursor() as cur:
        cur.execute(
            "TRUNCATE rail.users, rail.train_runs, rail.transaction_log, rail.audit_log, "
            "rail.lock_events, rail.deadlock_events, rail.alerts, rail.invariant_violations, "
            "rail.metrics_snapshots, rail.load_test_runs CASCADE"
        )
        cur.execute("DELETE FROM rail.train_coach_composition WHERE train_no >= '97000'")
        cur.execute("DELETE FROM rail.train_running_days WHERE train_no >= '97000'")
        cur.execute("DELETE FROM rail.train_routes WHERE train_no >= '97000'")
        cur.execute("DELETE FROM rail.trains WHERE train_no >= '97000'")
        cur.execute("DELETE FROM rail.stations WHERE station_code ~ '^(Z[0-9]{2}[A-Z]|F[0-9]{3})$'")
