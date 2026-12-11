# ruff: noqa: E501
"""Module 4 tests: stations, search, availability (overlap rules, cache), fares."""

from datetime import date, time, timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.catalog.models import (
    CoachType,
    Station,
    Train,
    TrainCoachComposition,
    TrainRoute,
    TrainRunningDay,
)
from apps.catalog.services.availability import get_availability, invalidate
from apps.catalog.services.fare import quote_fare
from apps.catalog.services.search import attach_classes, search_trains
from apps.inventory.models import SeatSegmentInventory, TrainRun
from apps.inventory.services import create_run, open_run

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded() -> date:
    call_command("seed_demo", verbosity=0)
    return timezone.localdate() + timedelta(days=7)


@pytest.fixture
def abcd() -> TrainRun:
    """Train 99001 over A-B-C-D (segments 1,2,3) with one SL coach (72 seats)."""
    for code in "ABCD":
        Station.objects.create(
            station_code=f"ST{code}", station_name=f"Stn {code}", city=f"City {code}",
            state="K", zone_code="SWR",
        )  # fmt: skip
    Train.objects.create(
        train_no="99001", train_name="Test Express", train_type="MAIL_EXPRESS",
        source_id="STA", dest_id="STD",
    )  # fmt: skip
    for seq, code, km in ((1, "A", 0), (2, "B", 100), (3, "C", 200), (4, "D", 300)):
        TrainRoute.objects.create(
            train_id="99001", stop_seq=seq, station_id=f"ST{code}", distance_km=km,
            arrival_time=None if seq == 1 else time(10 + seq, 0),
            departure_time=None if seq == 4 else time(10 + seq, 5),
        )  # fmt: skip
    for wd in range(1, 8):
        TrainRunningDay.objects.create(train_id="99001", weekday=wd)
    TrainCoachComposition.objects.create(
        train_id="99001", coach_label="S1", position_no=1,
        coach_type=CoachType.objects.get(travel_class_id="SL"),
    )  # fmt: skip
    call_command("seed_demo", verbosity=0)  # creates layouts + reference data
    run = create_run("99001", timezone.localdate() + timedelta(days=3))
    return open_run(run.run_id)


# --- stations ---------------------------------------------------------------------------
def test_station_autocomplete_orders_exact_code_first(seeded: date) -> None:
    Station.objects.create(
        station_code="XDV",
        station_name="Davangere Road",
        city="Davangere",
        state="K",
        zone_code="SWR",
    )
    rows = APIClient().get("/api/v1/catalog/stations?q=dvg").json()
    assert rows[0]["code"] == "DVG"
    rows = APIClient().get("/api/v1/catalog/stations/?q=ban").json()
    assert rows == [] or all("ban" in (r["name"] + r["city"] + r["code"]).lower() for r in rows)
    by_city = APIClient().get("/api/v1/catalog/stations?q=hubb").json()
    assert [r["code"] for r in by_city] == ["UBL"]
    assert len(APIClient().get("/api/v1/catalog/stations?q=a").json()) <= 10


# --- search -----------------------------------------------------------------------------
def test_search_sbc_ubl_returns_16589_with_288_sleeper_seats(seeded: date) -> None:
    resp = APIClient().get(
        "/api/v1/catalog/trains/search",
        {"from": "SBC", "to": "UBL", "date": seeded.isoformat(), "class": "SL", "quota": "GN"},
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    train = next(r for r in results if r["train_no"] == "16589")
    assert train["from"]["code"] == "SBC" and train["to"]["code"] == "UBL"
    assert train["distance_km"] == 405
    assert train["duration_minutes"] == (1 * 1440) + (4 * 60 + 30) - (21 * 60)
    sl = train["classes"][0]
    assert sl["class_code"] == "SL"
    assert sl["availability"] == {"status": "AVAILABLE", "available": 288, "rac": 36, "wl": 0}
    assert Decimal(sl["fare"]) == Decimal("242.75")
    assert train["running_days"] == [1, 2, 3, 4, 5, 6, 7]


def test_search_requires_params_and_rejects_same_station(seeded: date) -> None:
    client = APIClient()
    assert client.get("/api/v1/catalog/trains/search", {"from": "SBC"}).status_code == 400
    same = client.get(
        "/api/v1/catalog/trains/search",
        {"from": "SBC", "to": "SBC", "date": seeded.isoformat()},
    )
    assert same.status_code == 422 and same.json()["error"]["code"] == "SAME_STATION"


def test_search_finds_train_that_left_origin_the_day_before(seeded: date) -> None:
    # 16589 reaches UBL (stop 4, day_offset 1) the day after it leaves SBC.
    on_boarding_day = seeded + timedelta(days=1)
    hits = search_trains("UBL", "BGM", on_boarding_day)
    assert [h.train_no for h in hits] == ["16589"]
    assert hits[0].journey_date == seeded
    assert search_trains("UBL", "BGM", seeded) == []  # same date: no run leaves origin on D-1


def test_search_query_budget(seeded: date, django_assert_max_num_queries: object) -> None:
    cache.clear()
    with django_assert_max_num_queries(6):  # type: ignore[operator]
        hits = search_trains("SBC", "UBL", seeded)
        rows = attach_classes(hits, "GN")
    assert rows and {c["class_code"] for c in rows[0]["classes"]} == {"SL", "3A", "2A"}


def test_search_ignores_scheduled_and_inactive(seeded: date) -> None:
    TrainRun.objects.filter(train_id="16589", journey_date=seeded).update(run_status="SCHEDULED")
    assert "16589" not in [h.train_no for h in search_trains("SBC", "UBL", seeded)]


# --- availability: segment overlap ----------------------------------------------------
def test_overlap_rule_on_abcd(abcd: TrainRun) -> None:
    seat_id = (
        SeatSegmentInventory.objects.filter(run_id=abcd.run_id).order_by("seat_id").first().seat_id  # type: ignore[union-attr]
    )
    # Someone holds the seat A>C, i.e. segments 1 and 2.
    SeatSegmentInventory.objects.filter(seat_id=seat_id, segment_no__in=[1, 2]).update(
        status="BLOCKED"
    )
    cache.clear()
    av = lambda f, t: get_availability(abcd.run_id, "SL", "GN", f, t).available  # noqa: E731
    assert av(1, 3) == 71  # A>C: taken
    assert av(2, 4) == 71  # B>D: overlaps on segment 2 -> unavailable
    assert av(3, 4) == 72  # C>D: free again
    assert av(1, 2) == 71  # A>B: taken
    assert av(1, 4) == 71  # A>D


def test_status_rac_wl_regret(abcd: TrainRun) -> None:
    SeatSegmentInventory.objects.filter(run_id=abcd.run_id).update(status="BLOCKED")
    cache.clear()
    a = get_availability(abcd.run_id, "SL", "GN", 1, 4)
    assert (a.status, a.available, a.rac, a.wl) == ("RAC", 0, 9, 0)
    from apps.inventory.models import ClassAvailability

    ClassAvailability.objects.filter(run_id=abcd.run_id).update(rac_capacity=0, wl_limit=0)
    invalidate(abcd.run_id, "SL")
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).status == "REGRET"
    ClassAvailability.objects.filter(run_id=abcd.run_id).update(wl_limit=5)
    invalidate(abcd.run_id, "SL")
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).status == "WL"


def test_cache_hit_then_invalidation(abcd: TrainRun) -> None:
    cache.clear()
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).available == 72
    SeatSegmentInventory.objects.filter(run_id=abcd.run_id, seat_id=SeatSegmentInventory.objects.filter(run_id=abcd.run_id).first().seat_id).update(status="BLOCKED")  # type: ignore[union-attr]
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).available == 72  # stale: cache hit
    assert cache.get(f"avail:{abcd.run_id}:SL:GN:1:4") is not None
    invalidate(abcd.run_id, "SL")
    assert cache.get(f"avail:{abcd.run_id}:SL:GN:1:4") is None
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).available == 71


def test_availability_endpoint(abcd: TrainRun) -> None:
    resp = APIClient().get(
        f"/api/v1/catalog/runs/{abcd.run_id}/availability",
        {"from": "STB", "to": "STD", "class": "SL"},
    )
    assert resp.status_code == 200
    assert resp.json()["classes"] == [
        {
            "class_code": "SL",
            "availability": {"status": "AVAILABLE", "available": 72, "rac": 9, "wl": 0},
        }
    ]
    bad = APIClient().get(
        f"/api/v1/catalog/runs/{abcd.run_id}/availability", {"from": "STD", "to": "STA"}
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_STATION_ORDER"
    assert (
        APIClient()
        .get("/api/v1/catalog/runs/999999/availability", {"from": "A", "to": "B"})
        .status_code
        == 404
    )


# --- train detail -----------------------------------------------------------------------
def test_train_detail(seeded: date) -> None:
    data = APIClient().get("/api/v1/catalog/trains/16589").json()
    assert [s["station_code"] for s in data["route"]] == ["SBC", "YPR", "DVG", "UBL", "LD", "BGM"]
    assert APIClient().get("/api/v1/catalog/trains/00000").status_code == 404


# --- fares ------------------------------------------------------------------------------
def test_fare_sl_gn(seeded: date) -> None:
    q = quote_fare(
        train_type="MAIL_EXPRESS", class_code="SL", quota_code="GN", distance_km=405, on_date=seeded
    )
    assert (q.base, q.reservation_fee, q.superfast_charge, q.tatkal_charge, q.gst, q.total) == (
        Decimal("222.75"), Decimal("20.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("242.75"),
    )  # fmt: skip


def test_fare_3a_tatkal_clamped_to_min_and_max(seeded: date) -> None:
    low = quote_fare(
        train_type="MAIL_EXPRESS", class_code="3A", quota_code="TQ", distance_km=405, on_date=seeded
    )
    assert low.base == Decimal("587.25") and low.tatkal_charge == Decimal(
        "300.00"
    )  # 30% = 176.18 -> min
    assert low.gst == Decimal("46.36") and low.total == Decimal("973.61")
    high = quote_fare(
        train_type="SUPERFAST", class_code="3A", quota_code="TQ", distance_km=2354, on_date=seeded
    )
    assert high.base == Decimal("3754.63") and high.tatkal_charge == Decimal("400.00")  # 30% -> max
    assert high.superfast_charge == Decimal("45.00")
    assert high.gst == Decimal("211.98") and high.total == Decimal("4451.61")


def test_fare_falls_back_for_ladies_and_premium_tatkal(seeded: date) -> None:
    ld = quote_fare(
        train_type="MAIL_EXPRESS", class_code="SL", quota_code="LD", distance_km=405, on_date=seeded
    )
    assert ld.total == Decimal("242.75")  # LD uses the GN rule
    pt = quote_fare(
        train_type="MAIL_EXPRESS", class_code="SL", quota_code="PT", distance_km=405, on_date=seeded
    )
    assert pt.tatkal_charge > 0  # PT uses the TQ rule and pays tatkal


def test_fare_endpoint(seeded: date) -> None:
    run = TrainRun.objects.get(train_id="16589", journey_date=seeded)
    resp = APIClient().get(
        "/api/v1/catalog/fare",
        {"run_id": run.run_id, "from": "sbc", "to": "ubl", "class": "sl", "quota": "gn", "age": 8},
    )
    assert resp.status_code == 200
    assert Decimal(resp.json()["total"]) == Decimal("242.75") and resp.json()["distance_km"] == 405
    assert APIClient().get("/api/v1/catalog/fare", {"run_id": run.run_id}).status_code == 400
