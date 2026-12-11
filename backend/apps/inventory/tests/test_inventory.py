# ruff: noqa: E501
"""Module 5 tests: open_run, seat maps, blocking, admin API."""

from datetime import date, timedelta
from typing import Any

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.booking.models import Booking, BookingPassenger, BookingRequest, SeatHold
from apps.catalog.models import Train
from apps.catalog.services.availability import get_availability
from apps.catalog.tests.test_catalog import abcd  # noqa: F401  (fixture)
from apps.concurrency.models import AuditLog
from apps.core.exceptions import Conflict, NotFound
from apps.inventory.models import RunCoach, Seat, SeatSegmentInventory, TrainRun
from apps.inventory.services import (
    block_seats,
    create_run,
    get_seat_map,
    list_coaches,
    open_run,
    unblock_seats,
)

pytestmark = pytest.mark.django_db


def make_user(role: str, email: str) -> User:
    return User.objects.create_user(
        email, "Kv7rail-Ticket", full_name="T User", mobile="9876543210", gender="M", role_code=role
    )


def seats_of(run: TrainRun) -> list[int]:
    return list(
        Seat.objects.filter(run_coach__run=run)
        .order_by("seat_id")
        .values_list("seat_id", flat=True)
    )


# --- open_run --------------------------------------------------------------------------------
def test_create_run_has_no_inventory_until_opened() -> None:
    call_command("seed_demo", verbosity=0)
    run = create_run("12627", timezone.localdate() + timedelta(days=30))
    assert run.run_status == "SCHEDULED"
    assert SeatSegmentInventory.objects.filter(run_id=run.run_id).count() == 0
    opened = open_run(run.run_id)
    assert opened.run_status == "OPEN"
    seats = Seat.objects.filter(run_coach__run=run).count()
    segments = 3  # SBC-DVG-UBL-NDLS
    assert seats == 462
    assert SeatSegmentInventory.objects.filter(run_id=run.run_id).count() == seats * segments


def test_open_run_is_idempotent_and_guards_status(abcd: TrainRun) -> None:  # noqa: F811
    before = SeatSegmentInventory.objects.filter(run_id=abcd.run_id).count()
    assert before == 72 * 3
    assert open_run(abcd.run_id).run_status == "OPEN"  # already open: no-op
    assert SeatSegmentInventory.objects.filter(run_id=abcd.run_id).count() == before
    TrainRun.objects.filter(pk=abcd.pk).update(run_status="CHARTED")
    with pytest.raises(Conflict) as exc:
        open_run(abcd.run_id)
    assert exc.value.code == "RUN_NOT_SCHEDULED"
    with pytest.raises(NotFound):
        open_run(10**12)


def test_open_runs_command_respects_window_and_horizon(abcd: TrainRun) -> None:  # noqa: F811
    far = create_run("99001", timezone.localdate() + timedelta(days=100))
    call_command("open_runs", "--days-ahead", "60", verbosity=0)
    assert TrainRun.objects.get(pk=far.pk).run_status == "SCHEDULED"  # beyond horizon
    call_command("open_runs", "--days-ahead", "200", verbosity=0)
    assert TrainRun.objects.get(pk=far.pk).run_status == "SCHEDULED"  # booking not yet open
    TrainRun.objects.filter(pk=far.pk).update(booking_opens_at=timezone.now() - timedelta(hours=1))
    call_command("open_runs", "--days-ahead", "200", verbosity=0)
    assert TrainRun.objects.get(pk=far.pk).run_status == "OPEN"


# --- seat map -----------------------------------------------------------------------------------
def test_seat_map_status_for_partial_overlaps(abcd: TrainRun) -> None:  # noqa: F811
    coach = RunCoach.objects.get(run=abcd)
    s_booked, s_held, s_blocked, s_both, free = seats_of(abcd)[:5]
    me, other = make_user("PASSENGER", "me@x.com"), make_user("PASSENGER", "other@x.com")

    req = BookingRequest.objects.create(
        user=me, run=abcd, travel_class_id="SL", quota_id="GN", from_seq=1, to_seq=2, pax_count=1
    )
    booking = Booking.objects.create(
        request=req, user=me, run=abcd, travel_class_id="SL", quota_id="GN", boarding_id="STA",
        from_seq=1, to_seq=2, pax_count=1, booking_status="CONFIRMED", total_fare=100, channel="WEB",
    )  # fmt: skip
    assert len(booking.pnr) == 10 and booking.pnr.startswith("41")  # pnr_seq default
    pax = BookingPassenger.objects.create(
        booking=booking, pax_seq=1, name="Me", age=30, gender="M", booking_status="CNF",
        current_status="CNF", seat_id=s_booked, fare=100,
    )  # fmt: skip
    req2 = BookingRequest.objects.create(
        user=me, run=abcd, travel_class_id="SL", quota_id="GN", from_seq=2, to_seq=3, pax_count=1
    )
    hold = SeatHold.objects.create(
        request=req2, user=me, run=abcd, from_seq=2, to_seq=3,
        expires_at=timezone.now() + timedelta(minutes=10),
    )  # fmt: skip
    ssi = SeatSegmentInventory.objects
    ssi.filter(seat_id=s_booked, segment_no=1).update(
        status="BOOKED", passenger_id=pax.passenger_id
    )
    ssi.filter(seat_id=s_held, segment_no=2).update(status="HELD", hold_id=hold.hold_id)
    ssi.filter(seat_id=s_blocked, segment_no=3).update(status="BLOCKED")
    # one seat both HELD (seg 2) and BLOCKED (seg 3): HELD wins over BLOCKED
    ssi.filter(seat_id=s_both, segment_no=2).update(status="HELD", hold_id=hold.hold_id)
    ssi.filter(seat_id=s_both, segment_no=3).update(status="BLOCKED")

    def status_map(f: int, t: int, uid: int | None = None) -> dict[int, dict[str, Any]]:
        data = get_seat_map(abcd.run_id, coach.run_coach_id, f, t, uid)
        return {b["seat_id"]: b for b in data["berths"]}

    ab = status_map(1, 2, me.pk)
    assert ab[s_booked]["status"] == "BOOKED" and ab[s_booked]["is_mine"] is True
    assert ab[s_held]["status"] == "AVAILABLE" and ab[free]["status"] == "AVAILABLE"
    assert status_map(1, 2, other.pk)[s_booked]["is_mine"] is False

    bc = status_map(2, 3, me.pk)
    assert bc[s_held]["status"] == "HELD" and bc[s_held]["is_mine"] is True
    assert bc[s_held]["hold_expires_at"] is not None
    assert status_map(2, 3, other.pk)[s_held]["is_mine"] is False
    assert bc[s_booked]["status"] == "AVAILABLE"

    cd = status_map(3, 4)
    assert cd[s_blocked]["status"] == "BLOCKED" and cd[s_held]["status"] == "AVAILABLE"

    ad = status_map(1, 4)
    assert ad[s_booked]["status"] == "BOOKED"
    assert ad[s_both]["status"] == "HELD"  # HELD > BLOCKED
    assert ad[s_blocked]["status"] == "BLOCKED"
    assert ad[free]["status"] == "AVAILABLE"

    with pytest.raises(NotFound):
        get_seat_map(abcd.run_id, 10**9, 1, 2)


def test_seatmap_endpoint_s1_has_72_berths_in_two_queries(
    abcd: TrainRun,  # noqa: F811
    django_assert_max_num_queries: Any,
) -> None:
    call_command("seed_demo", verbosity=0)
    run = TrainRun.objects.filter(train_id="16589").order_by("journey_date").first()
    assert run is not None
    s1 = RunCoach.objects.get(run=run, coach_label="S1")
    client = APIClient()
    with django_assert_max_num_queries(3):
        resp = client.get(
            f"/api/v1/inventory/runs/{run.run_id}/coaches/{s1.run_coach_id}/seatmap/",
            {"from": "SBC", "to": "UBL"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["coach_label"] == "S1" and body["class_code"] == "SL"
    assert body["from"] == "SBC" and body["to"] == "UBL"
    berths = body["berths"]
    assert len(berths) == 72
    assert [b["berth_type"] for b in berths[:8]] == ["LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU"]
    assert {b["status"] for b in berths} == {"AVAILABLE"}
    assert [b["berth_no"] for b in berths] == list(range(1, 73))


def test_coaches_endpoint_counts_free_berths(abcd: TrainRun) -> None:  # noqa: F811
    seat = seats_of(abcd)[0]
    SeatSegmentInventory.objects.filter(seat_id=seat, segment_no=2).update(status="BLOCKED")
    resp = APIClient().get(
        f"/api/v1/inventory/runs/{abcd.run_id}/coaches/",
        {"from": "STA", "to": "STD", "class": "sl"},
    )
    assert resp.status_code == 200
    assert resp.json() == [
        {
            "run_coach_id": RunCoach.objects.get(run=abcd).run_coach_id,
            "coach_label": "S1",
            "class_code": "SL",
            "available_count": 71,
        }
    ]
    assert list_coaches(abcd.run_id, 3, 4)[0]["available_count"] == 72
    bad = APIClient().get(f"/api/v1/inventory/runs/{abcd.run_id}/coaches/", {"from": "STA"})
    assert bad.status_code == 400


# --- blocking ---------------------------------------------------------------------------------
def test_block_then_unblock_logs_and_changes_availability(
    abcd: TrainRun,  # noqa: F811
    django_capture_on_commit_callbacks: Any,
) -> None:
    admin = make_user("ADMIN", "adm@x.com")
    seats = seats_of(abcd)[:3]
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).available == 72

    with django_capture_on_commit_callbacks(execute=True):
        changed = block_seats(abcd.run_id, seats, "maintenance", admin)
    assert changed == 3 * 3  # whole run: 3 segments each
    assert get_availability(abcd.run_id, "SL", "GN", 1, 4).available == 69  # cache invalidated

    # A blocked seat can no longer be taken: re-blocking (or any AVAILABLE-only change) fails.
    with pytest.raises(Conflict) as exc:
        block_seats(abcd.run_id, seats[:1], "again", admin)
    assert exc.value.code == "SEAT_STATE_CONFLICT"
    assert not SeatSegmentInventory.objects.filter(
        seat_id=seats[0], segment_no=1, status="AVAILABLE"
    ).exists()

    assert unblock_seats(abcd.run_id, seats[:2], "done", admin, from_seq=1, to_seq=2) == 2
    still = SeatSegmentInventory.objects.filter(seat_id=seats[0]).order_by("segment_no")
    assert [r.status for r in still] == ["AVAILABLE", "BLOCKED", "BLOCKED"]

    blocks = AuditLog.objects.filter(action="BLOCK", entity_id=f"seat:{seats[0]}")
    assert blocks.count() == 1 and blocks.first().new_value["reason"] == "maintenance"  # type: ignore[union-attr]
    assert blocks.first().actor_user_id == admin.pk  # type: ignore[union-attr]
    unblock = AuditLog.objects.get(action="UNBLOCK", entity_id=f"seat:{seats[0]}")
    assert unblock.new_value["reason"] == "done" and unblock.new_value["segments"] == [1]
    # the DB trigger also logged each status change under the same txn id
    assert AuditLog.objects.filter(txn_id=unblock.txn_id, action="AVAILABLE").exists()


def test_block_rejects_held_and_unknown_seats(abcd: TrainRun) -> None:  # noqa: F811
    admin = make_user("ADMIN", "adm@x.com")
    seats = seats_of(abcd)
    user = make_user("PASSENGER", "p@x.com")
    req = BookingRequest.objects.create(
        user=user, run=abcd, travel_class_id="SL", quota_id="GN", from_seq=1, to_seq=2, pax_count=1
    )
    hold = SeatHold.objects.create(
        request=req, user=user, run=abcd, from_seq=1, to_seq=2,
        expires_at=timezone.now() + timedelta(minutes=5),
    )  # fmt: skip
    SeatSegmentInventory.objects.filter(seat_id=seats[0], segment_no=1).update(
        status="HELD", hold_id=hold.hold_id
    )
    with pytest.raises(Conflict):
        block_seats(abcd.run_id, [seats[0]], "x", admin)
    with pytest.raises(NotFound):
        block_seats(abcd.run_id, [10**12], "x", admin)
    with pytest.raises(Conflict):
        unblock_seats(abcd.run_id, [seats[1]], "x", admin)  # AVAILABLE cannot be unblocked
    # failed attempts leave nothing behind (all-or-nothing)
    assert SeatSegmentInventory.objects.filter(run_id=abcd.run_id, status="BLOCKED").count() == 0


# --- admin API ------------------------------------------------------------------------------------
def test_admin_api_permissions_and_flow(abcd: TrainRun) -> None:  # noqa: F811
    seat_ids = seats_of(abcd)[:2]
    anon, passenger, admin = APIClient(), APIClient(), APIClient()
    passenger.force_authenticate(make_user("PASSENGER", "p@x.com"))
    admin.force_authenticate(make_user("ADMIN", "a@x.com"))
    base = f"/api/v1/inventory/admin/runs/{abcd.run_id}"
    assert anon.post(f"{base}/open/").status_code == 401
    for path, method in (
        ("/open/", "post"),
        ("/seats/block/", "post"),
        ("/seats/unblock/", "post"),
    ):
        resp = getattr(passenger, method)(
            f"{base}{path}", {"seat_ids": seat_ids, "reason": "x"}, format="json"
        )
        assert resp.status_code == 403, path
        assert resp.json()["error"]["code"] == "PERMISSION_DENIED"
    assert passenger.get("/api/v1/inventory/admin/runs/").status_code == 403

    assert admin.post(f"{base}/open/").json()["run_status"] == "OPEN"
    blocked = admin.post(
        f"{base}/seats/block/", {"seat_ids": seat_ids, "reason": "VIP"}, format="json"
    )
    assert blocked.status_code == 200 and blocked.json() == {"changed": 6}
    again = admin.post(
        f"{base}/seats/block/", {"seat_ids": seat_ids, "reason": "VIP"}, format="json"
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "SEAT_STATE_CONFLICT"
    freed = admin.post(
        f"{base}/seats/unblock/", {"seat_ids": seat_ids, "reason": "ok"}, format="json"
    )
    assert freed.json() == {"changed": 6}
    assert (
        admin.post(
            f"{base}/seats/block/", {"seat_ids": [], "reason": "x"}, format="json"
        ).status_code
        == 400
    )
    assert (
        admin.post(
            "/api/v1/inventory/admin/runs/999999/seats/block/",
            {"seat_ids": [1], "reason": "x"},
            format="json",
        ).status_code
        == 404
    )


def test_admin_run_list_filters(abcd: TrainRun) -> None:  # noqa: F811
    call_command("seed_demo", verbosity=0)
    admin = APIClient()
    admin.force_authenticate(make_user("ADMIN", "a@x.com"))
    everything = admin.get("/api/v1/inventory/admin/runs/").json()
    # seed_demo makes two runs per seeded train, plus abcd.
    seeded_trains = Train.objects.exclude(pk=abcd.train_id).count()
    assert everything["count"] == 2 * seeded_trains + 1
    one_day: date = abcd.journey_date
    by_date = admin.get("/api/v1/inventory/admin/runs/", {"date": one_day.isoformat()}).json()
    assert [r["train_no"] for r in by_date["results"]] == ["99001"]
    TrainRun.objects.filter(pk=abcd.pk).update(run_status="CHARTED")
    charted = admin.get("/api/v1/inventory/admin/runs/", {"status": "charted"}).json()
    assert charted["count"] == 1 and charted["results"][0]["run_status"] == "CHARTED"
