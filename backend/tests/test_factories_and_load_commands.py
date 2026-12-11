"""The factories / builders and the load-test management commands."""

import json
import re
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from apps.accounts.models import User
from apps.booking.models import Booking, BookingPassenger, SeatHold
from apps.concurrency.models import AuditLog, DeadlockEvent, LockEvent
from apps.inventory.models import SeatSegmentInventory
from apps.monitoring.models import Alert, InvariantViolation, LoadTestRun, MetricsSnapshot
from tests.factories import (
    AlertFactory,
    AuditLogFactory,
    DeadlockEventFactory,
    InvariantViolationFactory,
    LoadTestRunFactory,
    LockEventFactory,
    MetricsSnapshotFactory,
    UserFactory,
    make_booking,
    make_hold,
    make_open_run,
    make_users,
    purge_world,
)

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])


@pytest.fixture
def seeded() -> Any:
    call_command("seed_demo", verbosity=0)
    yield
    purge_world()
    with connection.cursor() as cur:
        cur.execute("DELETE FROM rail.users WHERE email LIKE '%@load.test'")


def test_make_open_run_builds_train_run_seats_and_users(seeded: Any) -> None:
    w = make_open_run(coaches={"SL": 1}, stations=3, users=3)
    assert w.run.run_status == "OPEN" and len(w.stations) == 3 and len(w.users) == 3
    assert len(w.seats) == 72 and len(w.coaches) == 1
    rows = SeatSegmentInventory.objects.filter(run_id=w.run.run_id)
    assert rows.count() == 72 * 2 and set(rows.values_list("status", flat=True)) == {"AVAILABLE"}


def test_builders_hold_and_book_through_the_real_services(seeded: Any) -> None:
    w = make_open_run(coaches={"SL": 1}, stations=3, users=2)
    held = make_hold(w, w.users[0], seats=[w.seats[0]])
    assert isinstance(held, SeatHold) and held.status == "ACTIVE"
    booking = make_booking(w, w.users[1], pax_count=2)
    assert isinstance(booking, Booking) and booking.booking_status == "CONFIRMED"
    assert BookingPassenger.objects.filter(booking=booking).count() == 2
    # a second train can reuse the first one's route
    again = make_open_run(w.train, journey_date=w.run.journey_date + timedelta(days=1))
    assert again.stations == w.stations and again.run.run_id != w.run.run_id


def test_plain_row_factories_create_valid_rows(seeded: Any) -> None:
    user = UserFactory(full_name="Asha Rao")
    assert user.check_password("Kv7rail-Ticket") and user.full_name == "Asha Rao"
    assert (
        len(make_users(3, "q")) == 3 and User.objects.filter(username__startswith="q").count() == 3
    )
    assert Alert.objects.filter(pk=AlertFactory().pk).exists()
    assert InvariantViolation.objects.filter(pk=InvariantViolationFactory().pk).exists()
    assert LoadTestRun.objects.filter(pk=LoadTestRunFactory().pk, double_bookings=0).exists()
    assert MetricsSnapshot.objects.filter(pk=MetricsSnapshotFactory().pk).exists()
    assert LockEvent.objects.filter(pk=LockEventFactory().pk).exists()
    assert DeadlockEvent.objects.filter(pk=DeadlockEventFactory().pk).exists()
    assert AuditLog.objects.filter(pk=AuditLogFactory().pk).exists()


def test_seed_load_users_is_idempotent_and_valid(seeded: Any) -> None:
    out = StringIO()
    call_command("seed_load_users", "5", stdout=out)
    assert "5 load users created" in out.getvalue()
    out = StringIO()
    call_command("seed_load_users", "8", stdout=out)
    assert "3 load users created, 5 already existed" in out.getvalue()
    users = User.objects.filter(email__endswith="@load.test").order_by("email")
    assert users.count() == 8 and users[0].email == "load0001@load.test"
    assert all(re.fullmatch(r"[6-9][0-9]{9}", u.mobile) for u in users)
    assert users[0].check_password("Load@12345")


def test_make_load_run_creates_once_and_validates_the_date(seeded: Any) -> None:
    out = StringIO()
    call_command("make_load_run", "--train", "16589", "--date", "2031-03-04", stdout=out)
    first = json.loads(out.getvalue())
    out = StringIO()
    call_command("make_load_run", "--train", "16589", "--date", "2031-03-04", stdout=out)
    assert json.loads(out.getvalue())["run_id"] == first["run_id"]
    with pytest.raises(CommandError):
        call_command("make_load_run", "--date", "04/03/2031")
    out = StringIO()
    call_command("make_load_run", stdout=out)  # default date: a few days ahead
    assert json.loads(out.getvalue())["run_id"] != first["run_id"]


def test_world_namespace_shape(seeded: Any) -> None:
    w = make_open_run(coaches={"SL": 1}, stations=2)
    assert isinstance(w, SimpleNamespace) and w.users == [] and w.train.train_no
