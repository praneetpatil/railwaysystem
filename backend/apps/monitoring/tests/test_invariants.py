# ruff: noqa: E501, F811
"""Module 13 tests: every invariant is detected, alerts are raised once, clean data stays clean."""

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from prometheus_client import REGISTRY

from apps.booking.models import Booking, BookingPassenger, BookingRequest, SeatHold
from apps.booking.services import confirm_booking
from apps.booking.tests.test_confirm import pay  # noqa: F401
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    held_rows,
    hold,
    pax,
    world,
)
from apps.inventory.models import ClassAvailability, SeatSegmentInventory
from apps.monitoring import invariants
from apps.monitoring.models import Alert, InvariantViolation
from apps.waitlist.models import Cancellation, PromotionHistory, WaitlistQueue
from apps.waitlist.services import cancel as cancel_module
from apps.waitlist.services import cancel_passengers
from apps.waitlist.tests.test_cancel_promote import (  # noqa: F401
    block_others,
    confirm_seat,
    only_pax,
    wl_booking,
)

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])


@pytest.fixture(autouse=True)
def clean_monitoring() -> Any:
    yield
    InvariantViolation.objects.all().delete()
    Alert.objects.all().delete()


def codes() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for v in InvariantViolation.objects.order_by("violation_id"):
        out.setdefault(v.invariant_code, []).append(v.details)
    return out


def counter(code: str) -> float:
    return REGISTRY.get_sample_value("rail_invariant_violation_total", {"code": code}) or 0.0


def expire_hold(hold_id: int, seconds_ago: int) -> None:
    SeatHold.objects.filter(pk=hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=seconds_ago),
    )


def fake_confirmed_booking(world: Any, user: int, seat: int) -> BookingPassenger:
    """A CNF passenger on ``seat`` created behind the services' back (no inventory change)."""
    req = BookingRequest.objects.create(
        user=world.users[user],
        run=world.run,
        travel_class_id="SL",
        quota_id="GN",
        from_seq=1,
        to_seq=4,
        pax_count=1,
    )
    booking = Booking.objects.create(
        request=req, user=world.users[user], run=world.run, travel_class_id="SL", quota_id="GN", boarding_id="HSA",
        from_seq=1, to_seq=4, pax_count=1, booking_status="CONFIRMED", total_fare=1, channel="WEB",
    )  # fmt: skip
    return BookingPassenger.objects.create(
        booking=booking,
        pax_seq=1,
        name="Ghost",
        age=30,
        gender="M",
        booking_status="CNF",
        current_status="CNF",
        seat_id=seat,
        fare=1,
    )


# --- clean data ---------------------------------------------------------------------------------------
def test_clean_database_has_no_violations(world: Any) -> None:
    r = invariants.run_all_checks()
    assert (r.found, r.new, r.alerts, r.resolved) == (0, 0, 0, 0)
    assert InvariantViolation.objects.count() == 0 and Alert.objects.count() == 0
    assert set(invariants.QUERIES) == {
        "DOUBLE_BOOKING",
        "CAPACITY_MISMATCH",
        "ORPHAN_HOLD",
        "WL_ORDER_BROKEN",
        "CNF_WITHOUT_SEAT",
    }


def test_normal_flows_including_rac_sharing_and_promotion_raise_nothing(world: Any) -> None:
    confirm_seat(world, 0, world.seats[0])
    b1, b2 = wl_booking(world, 1), wl_booking(
        world, 2
    )  # a shared RAC berth: BOOKED rows owned by a RAC passenger
    hold(world, 3, [world.seats[10], world.seats[11]])  # an ACTIVE, unexpired hold
    assert invariants.run_all_checks().found == 0
    cancel_passengers(
        world.users[1], b1.pnr
    )  # owner leaves: berth handed over, RAC 2 is promoted to CNF
    assert only_pax(b2).current_status == "CNF"
    assert invariants.run_all_checks().found == 0
    assert InvariantViolation.objects.count() == 0


# --- DOUBLE_BOOKING / CNF_WITHOUT_SEAT ------------------------------------------------------------------------
def test_deliberate_double_booking_is_detected_with_critical_alerts(world: Any) -> None:
    booked = confirm_seat(world, 0, world.seats[0])
    before = counter("DOUBLE_BOOKING")
    ghost = fake_confirmed_booking(
        world, 1, world.seats[0]
    )  # a second CNF passenger on the same berth

    r = invariants.run_all_checks()
    found = codes()
    assert [d["kind"] for d in found["DOUBLE_BOOKING"]] == ["TWO_CNF"] * 3  # segments 1, 2, 3
    assert {d["segment"] for d in found["DOUBLE_BOOKING"]} == {1, 2, 3} and found["DOUBLE_BOOKING"][
        0
    ]["passengers"] == 2
    assert (
        found["CNF_WITHOUT_SEAT"][0]["passenger"] == ghost.passenger_id
        and found["CNF_WITHOUT_SEAT"][0]["booked_segments"] == 0
    )
    assert (r.found, r.new, r.alerts) == (4, 4, 4)
    alerts = Alert.objects.filter(source="INVARIANT")
    assert alerts.count() == 4 and {a.severity for a in alerts} == {"CRITICAL"}
    assert all(
        a.message.startswith(("DOUBLE_BOOKING:", "CNF_WITHOUT_SEAT:")) and a.acknowledged_at is None
        for a in alerts
    )
    assert counter("DOUBLE_BOOKING") - before == 3
    assert [r.passenger_id for r in held_rows(world.run.run_id, world.seats[0])] == [
        only_pax(booked.__class__.objects.get(pk=booked.pk)).passenger_id
    ] * 3  # the real booking is untouched

    again = invariants.run_all_checks()  # same problem: nothing new, no duplicate alerts
    assert (again.found, again.new, again.alerts) == (4, 0, 0) and Alert.objects.count() == 4

    BookingPassenger.objects.filter(pk=ghost.pk).delete()  # fixed
    fixed = invariants.run_all_checks()
    assert (fixed.found, fixed.new, fixed.resolved) == (0, 0, 4)
    assert not InvariantViolation.objects.filter(resolved=False).exists()


def test_booked_row_owned_by_a_cancelled_passenger(world: Any) -> None:
    booking = confirm_seat(world, 0, world.seats[0])
    BookingPassenger.objects.filter(booking=booking).update(current_status="CAN")
    invariants.run_all_checks()
    kinds = codes()["DOUBLE_BOOKING"]
    assert {d["kind"] for d in kinds} == {"BOOKED_WITHOUT_VALID_PASSENGER"} and len(kinds) == 3
    assert kinds[0]["passenger_status"] == "CAN"


def test_confirmed_passenger_whose_seat_rows_were_freed(world: Any) -> None:
    booking = confirm_seat(world, 0, world.seats[0])
    SeatSegmentInventory.objects.filter(seat_id=world.seats[0]).update(
        status="AVAILABLE", passenger_id=None
    )
    invariants.run_all_checks()
    d = codes()["CNF_WITHOUT_SEAT"]
    assert (
        len(d) == 1
        and d[0]["pnr"] == booking.pnr
        and d[0]["booked_segments"] == 0
        and d[0]["expected_segments"] == 3
    )
    assert Alert.objects.get(source="INVARIANT").severity == "CRITICAL"


# --- ORPHAN_HOLD ---------------------------------------------------------------------------------------------------
def test_expired_active_holds_respect_the_grace_period(world: Any, settings: Any) -> None:
    h = hold(world, 0, [world.seats[0]])
    expire_hold(h.hold.hold_id, 10)
    assert (
        invariants.run_all_checks().found == 0
    )  # 10 s < the 45 s grace (the expiry job runs every 30 s)
    expire_hold(h.hold.hold_id, 60)
    r = invariants.run_all_checks()
    assert r.new == 1 and codes()["ORPHAN_HOLD"][0]["kind"] == "ACTIVE_EXPIRED"
    assert Alert.objects.get().severity == "WARNING"
    assert (
        invariants.run_all_checks().new == 0
    )  # 'expired_since' keeps growing but is not part of the identity
    settings.INVARIANT_HOLD_GRACE_SECONDS = 5
    expire_hold(h.hold.hold_id, 10)
    assert invariants.run_all_checks().found == 1  # the same hold, flagged with a shorter grace


def test_held_rows_without_an_active_hold(world: Any) -> None:
    h = hold(world, 0, [world.seats[0], world.seats[1]])
    SeatHold.objects.filter(pk=h.hold.hold_id).update(status="RELEASED", closed_at=timezone.now())
    invariants.run_all_checks()
    d = codes()["ORPHAN_HOLD"]
    assert (
        len(d) == 1
        and d[0]["kind"] == "HELD_WITHOUT_ACTIVE_HOLD"
        and d[0]["rows"] == 6
        and d[0]["hold_status"] == "RELEASED"
    )


# --- WL_ORDER_BROKEN ------------------------------------------------------------------------------------------------
def three_waitlisted(world: Any) -> list[Booking]:
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=0)
    return [wl_booking(world, u) for u in (0, 1, 2)]


def test_waitlist_out_of_order_positions(world: Any) -> None:
    three_waitlisted(world)
    assert invariants.run_all_checks().found == 0
    WaitlistQueue.objects.filter(queue_position=1).update(
        enqueued_at=timezone.now() + timedelta(hours=1)
    )
    invariants.run_all_checks()
    d = codes()["WL_ORDER_BROKEN"]
    assert (
        d[0]["kind"] == "OUT_OF_ORDER"
        and d[0]["position"] == 2
        and Alert.objects.get().severity == "WARNING"
    )


def test_wl_passenger_promoted_while_an_earlier_one_stays(world: Any) -> None:
    bookings = three_waitlisted(world)
    third = only_pax(bookings[2])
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
    PromotionHistory.objects.create(
        cancellation=cancellation,
        passenger=third,
        from_status="WL",
        from_position=3,
        to_status="RAC",
    )  # WL 3 jumped the queue
    invariants.run_all_checks()
    d = codes()["WL_ORDER_BROKEN"]
    assert {x["kind"] for x in d} == {"OVERTAKEN"} and sorted(x["waiting_position"] for x in d) == [
        1,
        2,
    ]
    assert all(x["promoted_from"] == 3 for x in d)


def test_newcomers_cannot_jump_the_waitlist(world: Any, monkeypatch: Any) -> None:
    """RAC has a free place but WL 1 is still waiting (promotion not run yet): a new booking joins the WL."""
    monkeypatch.setattr(cancel_module, "_queue_promotion", lambda info: None)
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=1)
    first = wl_booking(world, 0)
    waiting = wl_booking(world, 1)
    assert only_pax(first).current_status == "RAC" and only_pax(waiting).current_status == "WL"
    cancel_passengers(
        world.users[0], first.pnr
    )  # a RAC place frees up, WL 1 has not been promoted yet
    newcomer = wl_booking(world, 2)
    assert (only_pax(newcomer).current_status, only_pax(newcomer).current_position) == ("WL", 2)
    assert invariants.run_all_checks().found == 0


# --- CAPACITY_MISMATCH --------------------------------------------------------------------------------------------------
def test_class_total_that_does_not_match_the_seats(world: Any) -> None:
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(total_seats=5)
    invariants.run_all_checks()
    d = codes()["CAPACITY_MISMATCH"]
    assert d == [
        {"kind": "CLASS_TOTAL", "class": "SL", "quota": "GN", "total_seats": 5, "seats": 144}
    ]
    assert Alert.objects.get().severity == "WARNING"


def test_resolved_violations_stay_in_history(world: Any) -> None:
    h = hold(world, 0, [world.seats[0]])
    expire_hold(h.hold.hold_id, 120)
    invariants.run_all_checks()
    SeatHold.objects.filter(pk=h.hold.hold_id).update(status="EXPIRED")
    SeatSegmentInventory.objects.filter(seat_id=world.seats[0]).update(
        status="AVAILABLE", hold_id=None
    )
    r = invariants.run_all_checks()
    assert (r.found, r.resolved) == (0, 1)
    assert (
        InvariantViolation.objects.count() == 1
        and InvariantViolation.objects.get().resolved is True
    )
    again = invariants.run_all_checks()
    assert (again.new, again.resolved) == (0, 0)


_ = confirm_booking
