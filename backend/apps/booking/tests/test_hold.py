# ruff: noqa: E501
"""Module 6 tests: seat holds against real PostgreSQL (committed transactions, real threads).

``rail`` tables are unmanaged, so Django's test flush does not clean them; the ``world``
fixture truncates everything it created.
"""

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection, connections
from django.utils import timezone
from django_redis import get_redis_connection
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.booking.models import BookingRequest, SeatHold
from apps.booking.services import create_hold, get_hold, release_hold
from apps.booking.services import hold as hold_module
from apps.catalog.models import (
    CoachType,
    Station,
    Train,
    TrainCoachComposition,
    TrainRoute,
    TrainRunningDay,
)
from apps.catalog.services import ensure_berth_layout
from apps.concurrency.models import TransactionLog
from apps.core.exceptions import (
    Conflict,
    DomainError,
    NoSeatsAvailable,
    NotFound,
    SeatTaken,
    ValidationFailed,
)
from apps.inventory.models import RunCoach, Seat, SeatSegmentInventory, TrainRun
from apps.inventory.services import create_run, open_run

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])

STN = ["HSA", "HSB", "HSC", "HSD"]


@pytest.fixture
def world(request: Any) -> Any:
    """Committed data: train 99003 (A-B-C-D, two SL coaches), an OPEN run, 20 passengers."""
    call_command("seed_demo", verbosity=0)  # fare rules, layouts, reference rows
    for code in STN:
        Station.objects.create(
            station_code=code, station_name=f"Hold {code}", city=code, state="K", zone_code="SWR"
        )
    Train.objects.create(
        train_no="99003", train_name="Hold Express", train_type="MAIL_EXPRESS",
        source_id="HSA", dest_id="HSD",
    )  # fmt: skip
    for seq, (code, km) in enumerate(zip(STN, (0, 100, 200, 300), strict=True), start=1):
        TrainRoute.objects.create(
            train_id="99003", stop_seq=seq, station_id=code, distance_km=km,
            arrival_time=None if seq == 1 else time(8 + seq, 0),
            departure_time=None if seq == 4 else time(8 + seq, 5),
        )  # fmt: skip
    for wd in range(1, 8):
        TrainRunningDay.objects.create(train_id="99003", weekday=wd)
    sl = CoachType.objects.get(travel_class_id="SL")
    ensure_berth_layout(sl)
    for pos, label in enumerate(("S1", "S2"), start=1):
        TrainCoachComposition.objects.create(
            train_id="99003", coach_label=label, coach_type=sl, position_no=pos
        )
    run = open_run(create_run("99003", timezone.localdate() + timedelta(days=3)).run_id)
    users = [
        User.objects.create_user(
            f"h{i}@hold.test", "Kv7rail-Ticket", full_name=f"Holder {i}",
            mobile="9876543210", gender="M",
        )
        for i in range(20)
    ]  # fmt: skip
    seats = list(
        Seat.objects.filter(run_coach__run=run)
        .order_by("run_coach_id", "berth_no")
        .values_list("seat_id", flat=True)
    )
    ns = SimpleNamespace(
        run=run, users=users, seats=seats, coaches=list(RunCoach.objects.filter(run=run))
    )
    try:
        get_redis_connection("default").flushdb()
    except Exception:  # noqa: BLE001
        pass
    yield ns
    with connection.cursor() as cur:
        cur.execute(
            "TRUNCATE rail.users, rail.train_runs, rail.transaction_log, rail.audit_log, "
            "rail.lock_events, rail.deadlock_events CASCADE"
        )
        cur.execute("DELETE FROM rail.train_coach_composition WHERE train_no = '99003'")
        cur.execute("DELETE FROM rail.train_running_days WHERE train_no = '99003'")
        cur.execute("DELETE FROM rail.train_routes WHERE train_no = '99003'")
        cur.execute("DELETE FROM rail.trains WHERE train_no = '99003'")
        cur.execute("DELETE FROM rail.stations WHERE station_code LIKE 'HS_'")


def pax(n: int = 1, **kw: Any) -> list[dict[str, Any]]:
    return [
        {"name": f"Pax {i}", "age": 30, "gender": "M", "berth_preference": "NONE", **kw}
        for i in range(n)
    ]


def hold(world: Any, user: int, seats: list[int] | None, f: str = "HSA", t: str = "HSD", **kw: Any):  # type: ignore[no-untyped-def]
    params: dict[str, Any] = dict(
        run_id=world.run.run_id, from_station=f, to_station=t, class_code="SL",
        passengers=pax(len(seats) if seats else kw.pop("n", 1)),
    )  # fmt: skip
    if seats:
        params["seat_ids"] = seats
    else:
        params["auto_allocate"] = True
    params.update(kw)
    return create_hold(world.users[user], **params)


def run_in_threads(fns: list[Callable[[], Any]]) -> list[Any]:
    """Run callables simultaneously; return results or the DomainError raised."""
    barrier = threading.Barrier(len(fns))

    def wrap(fn: Callable[[], Any]) -> Any:
        try:
            barrier.wait(timeout=30)
            return fn()
        except DomainError as exc:
            return exc
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(fns)) as pool:
        return list(pool.map(wrap, fns))


def held_rows(run_id: int, seat_id: int) -> list[SeatSegmentInventory]:
    return list(
        SeatSegmentInventory.objects.filter(run_id=run_id, seat_id=seat_id).order_by("segment_no")
    )


# --- happy path -----------------------------------------------------------------------------------
def test_hold_happy_path(world: Any) -> None:
    s1, s2 = world.seats[0], world.seats[1]
    result = hold(world, 0, [s1, s2])
    assert result.created and result.hold.status == "ACTIVE"
    ttl = (result.hold.expires_at - timezone.now()).total_seconds()
    assert 590 < ttl <= 600
    for seat in (s1, s2):
        rows = held_rows(world.run.run_id, seat)
        assert [r.status for r in rows] == ["HELD"] * 3
        assert {r.hold_id for r in rows} == {result.hold.hold_id}
        assert all(r.version == 1 for r in rows)
    assert [s["seat_id"] for s in result.seats] == [s1, s2]
    assert result.seats[0]["label"].startswith("S1/")
    assert result.fare_quote["pax_count"] == 2
    assert result.fare_quote["total"] == result.fare_quote["per_passenger"]["total"] * 2
    redis = get_redis_connection("default")
    assert redis.exists(f"seatlock:{world.run.run_id}:{s1}:1:4")
    stored = hold_module._load_pax(result.hold.hold_id)
    assert [p["seat_id"] for p in stored] == [s1, s2]
    req = BookingRequest.objects.get(pk=result.hold.request_id)
    assert req.status == "DONE" and req.request_type == "BOOK" and req.channel == "WEB"
    log = TransactionLog.objects.using("log").filter(txn_type="HOLD")
    assert log.count() == 1
    row = log.get()
    assert row.status == "COMMITTED" and row.request_id == req.request_id
    assert row.latency_ms is not None and row.ended_at is not None


def test_second_user_on_same_seat_gets_409_and_nothing_changes(world: Any) -> None:
    seat = world.seats[5]
    first = hold(world, 0, [seat])
    with pytest.raises(SeatTaken) as exc:
        hold(world, 1, [seat])
    assert exc.value.http_status == 409 and exc.value.details["seat_ids"] == [seat]
    assert {r.hold_id for r in held_rows(world.run.run_id, seat)} == {first.hold.hold_id}
    assert SeatHold.objects.count() == 1
    aborted = TransactionLog.objects.using("log").filter(status="ABORTED")
    assert aborted.count() == 1 and aborted.get().abort_reason == "NO_SEATS"


def test_overlapping_segment_conflict_but_disjoint_ranges_work(world: Any) -> None:
    seat = world.seats[7]
    hold(world, 0, [seat], "HSA", "HSC")  # segments 1,2
    with pytest.raises(SeatTaken):
        hold(world, 1, [seat], "HSB", "HSD")  # segments 2,3 overlap on 2
    ok = hold(world, 2, [seat], "HSC", "HSD")  # segment 3 is free
    assert ok.created
    rows = held_rows(world.run.run_id, seat)
    assert [r.status for r in rows] == ["HELD", "HELD", "HELD"]
    assert len({r.hold_id for r in rows}) == 2


def test_idempotent_replay_returns_same_hold(world: Any) -> None:
    key = uuid.uuid4()
    first = hold(world, 0, [world.seats[0]], idempotency_key=key)
    again = hold(world, 0, [world.seats[0]], idempotency_key=key)
    assert first.created and not again.created
    assert first.hold.hold_id == again.hold.hold_id
    assert again.seats[0]["seat_id"] == world.seats[0] and again.passengers
    assert SeatHold.objects.count() == 1
    with pytest.raises(Conflict) as exc:
        hold(world, 1, [world.seats[1]], idempotency_key=key)
    assert exc.value.code == "IDEMPOTENCY_KEY_REUSED"


def test_release_frees_seats_and_keys(world: Any) -> None:
    seat = world.seats[3]
    h = hold(world, 0, [seat])
    with pytest.raises(NotFound):
        release_hold(h.hold.hold_id, world.users[1])  # not the owner
    release_hold(h.hold.hold_id, world.users[0])
    assert [r.status for r in held_rows(world.run.run_id, seat)] == ["AVAILABLE"] * 3
    assert all(r.hold_id is None for r in held_rows(world.run.run_id, seat))
    h.hold.refresh_from_db()
    assert h.hold.status == "RELEASED" and h.hold.closed_at is not None
    redis = get_redis_connection("default")
    assert not redis.exists(f"seatlock:{world.run.run_id}:{seat}:1:4")
    assert not redis.exists(f"hold:{h.hold.hold_id}:pax")
    release_hold(h.hold.hold_id, world.users[0])  # second release is a no-op
    assert hold(world, 1, [seat]).created  # someone else can take it now
    assert get_hold(h.hold.hold_id, world.users[0])["status"] == "RELEASED"


def test_limits_and_validation(world: Any) -> None:
    hold(world, 0, [world.seats[0]])
    with pytest.raises(Conflict) as exc:
        hold(world, 0, [world.seats[1]])
    assert exc.value.code == "ACTIVE_HOLD_EXISTS"
    with pytest.raises(ValidationFailed):
        create_hold(world.users[1], run_id=world.run.run_id, from_station="HSA", to_station="HSD",
                    class_code="SL", passengers=pax(7), auto_allocate=True)  # fmt: skip
    with pytest.raises(ValidationFailed) as exc2:
        create_hold(world.users[1], run_id=world.run.run_id, from_station="HSA", to_station="HSD",
                    class_code="SL", passengers=pax(2), seat_ids=[world.seats[2]])  # fmt: skip
    assert exc2.value.code == "BAD_SEAT_COUNT"
    with pytest.raises(ValidationFailed):  # both seat_ids and auto_allocate
        create_hold(world.users[1], run_id=world.run.run_id, from_station="HSA", to_station="HSD",
                    class_code="SL", passengers=pax(1), seat_ids=[world.seats[2]], auto_allocate=True)  # fmt: skip
    with pytest.raises(ValidationFailed) as exc3:
        hold(world, 1, [10**12])
    assert exc3.value.code == "SEAT_NOT_IN_RUN"
    with pytest.raises(ValidationFailed) as exc4:
        hold(world, 1, [world.seats[2]], "HSD", "HSA")
    assert exc4.value.code == "INVALID_STATION_ORDER"
    TrainRun.objects.filter(pk=world.run.pk).update(run_status="CHARTED")
    with pytest.raises(Conflict) as exc5:
        hold(world, 1, [world.seats[2]])
    assert exc5.value.code == "RUN_NOT_OPEN"


def test_tatkal_quota_not_open_yet(world: Any) -> None:
    with pytest.raises(Conflict) as exc:
        hold(world, 0, [world.seats[0]], quota_code="TQ")
    assert exc.value.code == "QUOTA_NOT_OPEN" and "opens_at" in exc.value.details


# --- auto allocation ----------------------------------------------------------------------------------
def test_auto_allocate_keeps_group_of_four_in_one_compartment(world: Any) -> None:
    result = hold(world, 0, None, n=4)
    seats = Seat.objects.filter(pk__in=[s["seat_id"] for s in result.seats])
    assert len({s.run_coach_id for s in seats}) == 1
    assert len({s.compartment_no for s in seats}) == 1
    assert {s.run_coach_id for s in seats} == {world.coaches[0].run_coach_id}  # first coach
    assert all(r.status == "HELD" for s in seats for r in held_rows(world.run.run_id, s.seat_id))


def test_auto_allocate_honours_preference_and_senior_rule(world: Any) -> None:
    result = create_hold(
        world.users[0], run_id=world.run.run_id, from_station="HSA", to_station="HSD",
        class_code="SL", auto_allocate=True,
        passengers=[
            {"name": "A", "age": 30, "gender": "F", "berth_preference": "UB"},
            {"name": "B", "age": 68, "gender": "M", "berth_preference": "NONE"},
        ],
    )  # fmt: skip
    by_pax = {p["name"]: Seat.objects.get(pk=p["seat_id"]).berth_type for p in result.passengers}
    assert by_pax == {"A": "UB", "B": "LB"}


def test_no_seats_raises_with_rac_wl_details_and_logs_abort(world: Any) -> None:
    SeatSegmentInventory.objects.filter(run_id=world.run.run_id).update(status="BLOCKED")
    with pytest.raises(NoSeatsAvailable) as exc:
        hold(world, 0, None, n=2)
    assert exc.value.code == "NO_SEATS" and exc.value.details["status"] == "RAC"
    assert TransactionLog.objects.using("log").filter(status="ABORTED").count() == 1
    assert SeatHold.objects.count() == 0


def test_parallel_auto_allocations_never_overlap(world: Any) -> None:
    users = world.users[:6]
    results = run_in_threads([lambda u=u: create_hold(
        u, run_id=world.run.run_id, from_station="HSA", to_station="HSD", class_code="SL",
        auto_allocate=True, passengers=pax(4)) for u in users])  # fmt: skip
    assert all(not isinstance(r, Exception) for r in results), results
    all_seats = [s["seat_id"] for r in results for s in r.seats]
    assert len(all_seats) == 24 and len(set(all_seats)) == 24


# --- the headline guarantee: concurrency -------------------------------------------------------------
def _contend(world: Any, n: int = 20) -> list[Any]:
    seat = world.seats[10]
    return run_in_threads([lambda u=u: hold(world, u, [seat]) for u in range(n)])


def _assert_exactly_one_winner(world: Any, results: list[Any], n: int = 20) -> None:
    wins = [r for r in results if not isinstance(r, Exception)]
    losses = [r for r in results if isinstance(r, Exception)]
    assert len(wins) == 1, results
    assert len(losses) == n - 1 and all(isinstance(e, SeatTaken) for e in losses), losses
    rows = held_rows(world.run.run_id, world.seats[10])
    assert {r.hold_id for r in rows} == {wins[0].hold.hold_id}
    assert SeatHold.objects.filter(status="ACTIVE").count() == 1
    log = TransactionLog.objects.using("log").filter(txn_type="HOLD")
    assert log.filter(status="COMMITTED").count() == 1
    assert log.filter(status="ABORTED").count() == n - 1
    assert not log.filter(status="BEGIN").exists()


def test_20_threads_one_seat_exactly_one_success(world: Any) -> None:
    _assert_exactly_one_winner(world, _contend(world))


def test_20_threads_one_seat_with_redis_prefilter_disabled(world: Any, monkeypatch: Any) -> None:
    """Without the Redis pre-filter every thread reaches PostgreSQL: row locks decide."""
    monkeypatch.setattr(hold_module, "_acquire_keys", lambda *a, **k: [])
    _assert_exactly_one_winner(world, _contend(world))


# --- API ------------------------------------------------------------------------------------------------
def test_api_create_replay_status_release(world: Any) -> None:
    client, other = APIClient(), APIClient()
    client.force_authenticate(world.users[0])
    other.force_authenticate(world.users[1])
    body = {
        "run_id": world.run.run_id, "from_station": "hsa", "to_station": "hsd", "class_code": "sl",
        "seat_ids": [world.seats[0], world.seats[1]],
        "passengers": [{"name": "A B", "age": 40, "gender": "F"}, {"name": "C D", "age": 9, "gender": "M", "berth_preference": "LB"}],
    }  # fmt: skip
    key = str(uuid.uuid4())
    r1 = client.post(
        "/api/v1/booking/holds/", body, format="json", headers={"Idempotency-Key": key}
    )
    assert r1.status_code == 201, r1.content
    data = r1.json()
    assert len(data["seats"]) == 2 and data["fare_quote"]["pax_count"] == 2
    assert data["seats"][0]["label"].startswith("S1/")
    r2 = client.post(
        "/api/v1/booking/holds/", body, format="json", headers={"Idempotency-Key": key}
    )
    assert r2.status_code == 200 and r2.json()["hold_id"] == data["hold_id"]

    status = client.get(f"/api/v1/booking/holds/{data['hold_id']}/").json()
    assert status["status"] == "ACTIVE" and 590 < status["seconds_left"] <= 600
    assert other.get(f"/api/v1/booking/holds/{data['hold_id']}/").status_code == 404

    taken = other.post(
        "/api/v1/booking/holds/", {**body, "passengers": body["passengers"]}, format="json"
    )
    assert taken.status_code == 409
    assert taken.json()["error"]["code"] == "SEAT_TAKEN"
    assert sorted(taken.json()["error"]["details"]["seat_ids"]) == sorted(body["seat_ids"])

    assert client.delete(f"/api/v1/booking/holds/{data['hold_id']}/").status_code == 204
    assert client.get(f"/api/v1/booking/holds/{data['hold_id']}/").json()["status"] == "RELEASED"
    assert other.post("/api/v1/booking/holds/", body, format="json").status_code == 201


def test_api_validation_and_auth(world: Any) -> None:
    anon, client = APIClient(), APIClient()
    client.force_authenticate(world.users[0])
    assert anon.post("/api/v1/booking/holds/", {}, format="json").status_code == 401
    base = {
        "run_id": world.run.run_id, "from_station": "HSA", "to_station": "HSD", "class_code": "SL",
        "passengers": [{"name": "A", "age": 30, "gender": "M"}],
    }  # fmt: skip
    for bad in (
        {},
        {**base},  # neither seat_ids nor auto_allocate
        {**base, "auto_allocate": True, "seat_ids": [1]},
        {**base, "seat_ids": [1, 2]},
        {**base, "auto_allocate": True, "passengers": [{"name": "A", "age": 3, "gender": "M"}]},
        {**base, "auto_allocate": True, "passengers": [{"name": "A", "age": 30, "gender": "X"}]},
    ):
        resp = client.post("/api/v1/booking/holds/", bad, format="json")
        assert resp.status_code == 400, bad
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
    bad_key = client.post("/api/v1/booking/holds/", {**base, "auto_allocate": True}, format="json",
                          headers={"Idempotency-Key": "nope"})  # fmt: skip
    assert bad_key.status_code == 400
    ok = client.post("/api/v1/booking/holds/", {**base, "auto_allocate": True}, format="json")
    assert ok.status_code == 201 and len(ok.json()["seats"]) == 1


_ = date  # keep import used by type checkers


def test_api_hold_detail_and_passenger_update(world: Any) -> None:
    client, other = APIClient(), APIClient()
    client.force_authenticate(world.users[0])
    other.force_authenticate(world.users[1])
    body = {
        "run_id": world.run.run_id, "from_station": "HSA", "to_station": "HSD", "class_code": "SL",
        "seat_ids": [world.seats[0], world.seats[1]],
        "passengers": [{"name": "Passenger 1", "age": 30, "gender": "M"}, {"name": "Passenger 2", "age": 30, "gender": "M"}],
    }  # fmt: skip
    hold_id = client.post("/api/v1/booking/holds/", body, format="json").json()["hold_id"]
    detail = client.get(f"/api/v1/booking/holds/{hold_id}/").json()
    assert detail["from_station"] == "HSA" and detail["to_station"] == "HSD"
    assert detail["class_code"] == "SL" and detail["train_no"] == "99003"
    assert detail["fare_quote"]["pax_count"] == 2 and len(detail["passengers"]) == 2

    url = f"/api/v1/booking/holds/{hold_id}/passengers/"
    new = [
        {"name": "Asha Rao", "age": 41, "gender": "F", "berth_preference": "LB"},
        {"name": "Ravi Rao", "age": 44, "gender": "M"},
    ]
    ok = client.put(url, {"passengers": new}, format="json")
    assert ok.status_code == 200, ok.content
    after = client.get(f"/api/v1/booking/holds/{hold_id}/").json()["passengers"]
    assert [p["name"] for p in after] == ["Asha Rao", "Ravi Rao"]
    assert [p["seat_id"] for p in after] == [world.seats[0], world.seats[1]]  # berths unchanged

    assert (
        client.put(url, {"passengers": new[:1]}, format="json").json()["error"]["code"]
        == "BAD_PAX_COUNT"
    )
    assert (
        client.put(url, {"passengers": [{**new[0], "age": 2}, new[1]]}, format="json").status_code
        == 400
    )
    assert other.put(url, {"passengers": new}, format="json").status_code == 404
    client.delete(f"/api/v1/booking/holds/{hold_id}/")
    assert client.put(url, {"passengers": new}, format="json").status_code == 410


def test_api_waitlist_booking_requires_rac_or_wl_room(world: Any) -> None:
    client = APIClient()
    client.force_authenticate(world.users[0])
    resp = client.post(
        "/api/v1/booking/waitlist/",
        {"run_id": world.run.run_id, "from_station": "HSA", "to_station": "HSD", "class_code": "SL",
         "passengers": [{"name": "Asha Rao", "age": 41, "gender": "F"}]},
        format="json",
    )  # fmt: skip
    # either a RAC/WL booking is created or the regret error is explained; never a 500
    assert resp.status_code in (201, 409), resp.content
    if resp.status_code == 201:
        assert resp.json()["passengers"][0]["booking_status"].split("/")[0] in ("RAC", "WL", "CNF")
    else:
        assert resp.json()["error"]["code"] == "NO_SEATS"
    assert APIClient().post("/api/v1/booking/waitlist/", {}, format="json").status_code == 401
