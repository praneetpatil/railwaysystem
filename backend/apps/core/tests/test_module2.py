"""Module 2 tests: models, segment_range, berth layouts, seed idempotency, admin."""

from datetime import timedelta

import pytest
from django.apps import apps
from django.contrib import admin
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.booking.models import BookingRequest, SeatHold
from apps.catalog.models import BerthLayout, CoachType, FareRule, Train
from apps.core.admin_tables import TABLES
from apps.core.enums import SeatStatus
from apps.core.exceptions import ValidationFailed
from apps.inventory.models import Seat, SeatSegmentInventory, TrainRun

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded() -> None:
    call_command("seed_demo", verbosity=0)


def test_berth_layout_counts(seeded: None) -> None:
    for class_code, expected in {"SL": 72, "3A": 64, "2A": 46}.items():
        coach_type = CoachType.objects.get(travel_class_id=class_code)
        assert BerthLayout.objects.filter(coach_type=coach_type).count() == expected
    sl = CoachType.objects.get(travel_class_id="SL")
    rac = BerthLayout.objects.filter(coach_type=sl, is_rac_berth=True)
    assert rac.count() == 9 and all(b.berth_type == "SL" for b in rac)


def test_seed_is_idempotent(seeded: None) -> None:
    def counts() -> tuple[int, ...]:
        return (
            Train.objects.count(),
            User.objects.count(),
            FareRule.objects.count(),
            BerthLayout.objects.count(),
            TrainRun.objects.count(),
            Seat.objects.count(),
            SeatSegmentInventory.objects.count(),
        )

    before = counts()
    call_command("seed_demo", verbosity=0)
    assert counts() == before
    assert Train.objects.filter(train_no__in=["16589", "12627", "16585"]).count() == 3
    # seed_demo creates two runs (today + 7 and + 8) per train.
    assert TrainRun.objects.count() == 2 * Train.objects.count()
    assert User.objects.get(email="admin@rail.test").role_code == "ADMIN"


def test_segment_range(seeded: None) -> None:
    run = TrainRun.objects.get(
        train_id="16589", journey_date=timezone.localdate() + timedelta(days=7)
    )
    assert run.segment_range("SBC", "UBL") == (1, 4)
    with pytest.raises(ValidationFailed) as wrong_order:
        run.segment_range("UBL", "SBC")
    assert wrong_order.value.code == "INVALID_STATION_ORDER"
    with pytest.raises(ValidationFailed) as no_stop:
        run.segment_range("SBC", "NDLS")
    assert no_stop.value.code == "STATION_NOT_ON_ROUTE"


def test_enum_round_trip_held(seeded: None) -> None:
    run = TrainRun.objects.filter(train_id="16589").first()
    assert run is not None
    user = User.objects.get(email="p1@rail.test")
    req = BookingRequest.objects.create(
        user=user, run=run, travel_class_id="SL", quota_id="GN", from_seq=1, to_seq=2, pax_count=1
    )
    hold = SeatHold.objects.create(
        request=req, user=user, run=run, from_seq=1, to_seq=2,
        expires_at=timezone.now() + timedelta(minutes=10),
    )  # fmt: skip
    row = SeatSegmentInventory.objects.filter(run_id=run.run_id, class_code="SL").first()
    assert row is not None and row.status == SeatStatus.AVAILABLE
    row.status = SeatStatus.HELD
    row.hold = hold
    row.save()
    again = SeatSegmentInventory.objects.get(pk=row.pk)
    assert again.status == "HELD" and again.hold_id == hold.hold_id
    assert again.version == row.version  # trigger only audits; version is managed by services
    seat = Seat.objects.get(pk=again.seat_id)
    assert seat.label == f"{seat.run_coach.coach_label}/{seat.berth_no}/{seat.berth_type}"


def test_admin_lists_every_model(seeded: None) -> None:
    client = Client()
    client.force_login(User.objects.get(email="admin@rail.test"))
    app_labels = {
        "accounts",
        "catalog",
        "inventory",
        "booking",
        "waitlist",
        "payments",
        "concurrency",
        "monitoring",
    }
    registered = {m._meta.label for m in admin.site._registry if m._meta.app_label in app_labels}
    ours = {m._meta.label for m in apps.get_models() if m._meta.app_label in {
        "accounts", "catalog", "inventory", "booking", "waitlist", "payments",
        "concurrency", "monitoring"}}  # fmt: skip
    cpk = {c.model._meta.label for c in TABLES.values()}
    assert ours == registered | cpk
    for label in registered & ours:
        app_label, model_name = label.lower().split(".")
        url = f"/admin/{app_label}/{model_name}/"
        assert client.get(url).status_code == 200, url
    for key in TABLES:
        assert client.get(f"/admin/tables/{key}/").status_code == 200, key


def test_admin_search_train_number(seeded: None) -> None:
    client = Client()
    client.force_login(User.objects.get(email="admin@rail.test"))
    html = client.get("/admin/catalog/train/?q=12627").content.decode()
    assert "Karnataka Express" in html and "Mangaluru Express" not in html
