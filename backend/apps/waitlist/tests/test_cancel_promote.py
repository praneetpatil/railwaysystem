# ruff: noqa: E501, F811
"""Module 9 tests: cancellation, RAC berth hand-over, promotion order, charting."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.accounts.models import User
from apps.booking.models import Booking, BookingPassenger, BookingRequest, SeatHold
from apps.booking.services import confirm_booking, create_waitlisted_booking
from apps.booking.tests.test_confirm import client_for, pay  # noqa: F401
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    held_rows,
    hold,
    pax,
    run_in_threads,
    world,
)
from apps.core.exceptions import Conflict, ValidationFailed
from apps.inventory.models import ClassAvailability, SeatSegmentInventory, TrainRun
from apps.payments.models import Payment, Refund
from apps.realtime import publish
from apps.waitlist.models import Cancellation, PromotionHistory, WaitlistQueue
from apps.waitlist.services import cancel as cancel_module
from apps.waitlist.services import (
    cancel_passengers,
    prepare_chart,
    preview_cancellation,
    promote_after_release,
)
from apps.waitlist.services.timing import departure_at

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])


# --- helpers --------------------------------------------------------------------------------------
def confirm_seat(world: Any, user: int, seat: int) -> Booking:
    h = hold(world, user, [seat])
    p = pay(h.hold.hold_id, h.fare_quote["total"])
    return confirm_booking(h.hold.hold_id, p.payment_id)


def block_others(world: Any, keep: list[int]) -> None:
    SeatSegmentInventory.objects.filter(run_id=world.run.run_id, status="AVAILABLE").exclude(
        seat_id__in=keep
    ).update(status="BLOCKED")


def wl_booking(world: Any, user: int, *, paid: bool = False) -> Booking:
    payment_id = None
    if paid:
        req = BookingRequest.objects.create(
            user=world.users[user], run=world.run, travel_class_id="SL", quota_id="GN",
            from_seq=1, to_seq=4, pax_count=1,
        )  # fmt: skip
        stand_in = SeatHold.objects.create(
            request=req, user=world.users[user], run=world.run, from_seq=1, to_seq=4,
            expires_at=timezone.now() + timedelta(minutes=5),
        )  # fmt: skip
        payment_id = pay(stand_in.hold_id, "185.00").payment_id
    return create_waitlisted_booking(
        world.users[user], run_id=world.run.run_id, from_station="HSA", to_station="HSD",
        class_code="SL", passengers=pax(1), payment_id=payment_id,
    )  # fmt: skip


def only_pax(booking: Booking) -> BookingPassenger:
    return BookingPassenger.objects.get(booking=booking)


def queue(world: Any, kind: str) -> list[int]:
    return sorted(
        WaitlistQueue.objects.filter(run_id=world.run.run_id, queue_type=kind).values_list(
            "queue_position", flat=True
        )
    )


# --- cancellation -------------------------------------------------------------------------------------
def test_full_cancel_frees_seats_logs_and_creates_refunds(world: Any) -> None:
    booking = confirm_seat(world, 0, world.seats[0])
    owner = world.users[0]
    result = cancel_passengers(owner, booking.pnr, reason="plans changed")
    assert result.booking_status == "CANCELLED" and len(result.passengers) == 1
    c = result.passengers[0]
    assert c.status_before == "CNF" and c.freed_seat_id == world.seats[0]
    assert (c.cancellation_charge, c.refund_amount) == (
        Decimal("120.00"),
        Decimal("65.00"),
    )  # SL, > 48 h

    rows = held_rows(world.run.run_id, world.seats[0])
    assert [r.status for r in rows] == ["AVAILABLE"] * 3 and all(
        r.passenger_id is None for r in rows
    )
    assert {r.version for r in rows} == {3}  # hold, book, cancel
    p = only_pax(booking)
    assert (p.current_status, p.seat_id, p.current_position) == ("CAN", None, None)
    assert Booking.objects.get(pk=booking.pk).booking_status == "CANCELLED"
    cancellation = Cancellation.objects.get(passenger=p)
    assert cancellation.reason == "plans changed" and cancellation.cancelled_by_id == owner.pk
    assert cancellation.status_before == "CNF" and cancellation.freed_seat_id == world.seats[0]
    refund = Refund.objects.get(cancellation=cancellation)
    assert (
        refund.status == "PROCESSED"
        and refund.refund_amount == Decimal("65.00")
        and refund.cancellation_charge == Decimal("120.00")
    )
    assert refund.payment.booking_id == booking.pnr


def test_partial_cancel_keeps_the_other_passenger(world: Any) -> None:
    h = hold(world, 0, [world.seats[0], world.seats[1]])
    booking = confirm_booking(h.hold.hold_id, pay(h.hold.hold_id, h.fare_quote["total"]).payment_id)
    first, second = BookingPassenger.objects.filter(booking=booking).order_by("pax_seq")
    result = cancel_passengers(world.users[0], booking.pnr, [first.passenger_id])
    assert result.booking_status == "PARTIALLY_CANCELLED"
    assert [r.status for r in held_rows(world.run.run_id, world.seats[0])] == ["AVAILABLE"] * 3
    assert [r.status for r in held_rows(world.run.run_id, world.seats[1])] == ["BOOKED"] * 3
    assert BookingPassenger.objects.get(pk=second.pk).current_status == "CNF"
    again = cancel_passengers(world.users[0], booking.pnr)  # the remaining one
    assert again.booking_status == "CANCELLED" and len(again.passengers) == 1
    with pytest.raises(ValidationFailed) as exc:
        cancel_passengers(world.users[0], booking.pnr)
    assert exc.value.code == "NOTHING_TO_CANCEL"


def test_cancel_validation_and_chart_lock(world: Any) -> None:
    booking = confirm_seat(world, 0, world.seats[0])
    with pytest.raises(ValidationFailed) as exc:
        cancel_passengers(world.users[0], booking.pnr, [10**9])
    assert exc.value.code == "INVALID_PASSENGERS"
    TrainRun.objects.filter(pk=world.run.pk).update(run_status="CHARTED")
    with pytest.raises(Conflict) as exc2:
        cancel_passengers(world.users[0], booking.pnr)
    assert exc2.value.http_status == 409 and exc2.value.code == "CHART_PREPARED"
    assert only_pax(booking).current_status == "CNF"


def test_refund_time_bands_use_the_boarding_departure(world: Any) -> None:
    booking = confirm_seat(world, 0, world.seats[0])
    departs = departure_at(world.run, 1)
    preview = preview_cancellation(booking.pnr, now=departs - timedelta(hours=2))
    assert preview[0]["rule"] == "LESS_THAN_4H" and preview[0]["refund_amount"] == 0
    assert (
        preview_cancellation(booking.pnr, now=departs - timedelta(hours=30))[0]["rule"] == "H12_48"
    )
    assert preview_cancellation(booking.pnr)[0]["rule"] == "OVER_48H"
    result = cancel_passengers(world.users[0], booking.pnr, now=departs - timedelta(hours=2))
    assert result.passengers[0].refund_amount == 0
    refund = Refund.objects.get()
    assert refund.status == "PROCESSED" and refund.processed_at is not None  # nothing to pay out


def test_rac_berth_is_handed_to_the_partner_then_freed(world: Any) -> None:
    b1, b2 = wl_booking(world, 0), wl_booking(world, 1)
    block_others(world, [])  # no free seat: nobody can be promoted away from the shared berth
    p1, p2 = only_pax(b1), only_pax(b2)
    assert (p1.current_position, p2.current_position) == (1, 2) and p1.seat_id == p2.seat_id
    seat = p1.seat_id
    assert {r.passenger_id for r in held_rows(world.run.run_id, seat)} == {p1.passenger_id}

    cancel_passengers(world.users[0], b1.pnr)  # the owner leaves: the sharer inherits the berth
    assert {r.passenger_id for r in held_rows(world.run.run_id, seat)} == {p2.passenger_id}
    assert {r.status for r in held_rows(world.run.run_id, seat)} == {"BOOKED"}
    assert queue(world, "RAC") == [2]  # nobody renumbered
    assert BookingPassenger.objects.get(pk=p2.pk).seat_id == seat

    cancel_passengers(world.users[1], b2.pnr)  # last one out: berth is free again
    assert [r.status for r in held_rows(world.run.run_id, seat)] == ["AVAILABLE"] * 3
    assert Cancellation.objects.get(passenger=p2).freed_seat_id == seat


def test_cancelling_the_sharer_changes_no_inventory(world: Any) -> None:
    b1, b2 = wl_booking(world, 0), wl_booking(world, 1)
    block_others(world, [])
    seat = only_pax(b1).seat_id
    before = [(r.status, r.passenger_id, r.version) for r in held_rows(world.run.run_id, seat)]
    result = cancel_passengers(world.users[1], b2.pnr)
    assert result.passengers[0].freed_seat_id is None
    assert [
        (r.status, r.passenger_id, r.version) for r in held_rows(world.run.run_id, seat)
    ] == before


# --- promotion -----------------------------------------------------------------------------------------------
def build_queue(
    world: Any, cnf_users: list[int], rac_capacity: int, wl_users: list[int]
) -> tuple[list[Booking], list[Booking]]:
    """Confirm one seat per CNF user, block everything else, then queue the waitlisted users."""
    keep = world.seats[: len(cnf_users)]
    block_others(world, keep)
    confirmed = [confirm_seat(world, u, s) for u, s in zip(cnf_users, keep, strict=True)]
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=rac_capacity)
    queued = [wl_booking(world, u) for u in wl_users]
    return confirmed, queued


def test_cancel_promotes_rac1_to_cnf_and_wl1_to_rac_and_notifies(
    world: Any, monkeypatch: Any, mailoutbox: Any
) -> None:
    (a, b), queued = build_queue(world, [0, 1], 2, [2, 3, 4, 5])
    c, d, e, f = queued
    assert [only_pax(x).current_status for x in queued] == ["RAC", "RAC", "WL", "WL"]
    events: list[tuple[int, str, dict[str, Any]]] = []
    monkeypatch.setattr(
        publish, "user_event", lambda uid, ev, payload=None: events.append((uid, ev, payload or {}))
    )
    mailoutbox.clear()

    cancel_passengers(world.users[0], a.pnr)  # frees seat 0 -> promotion runs right after commit

    pc, pe = only_pax(c), only_pax(e)
    assert (pc.current_status, pc.seat_id) == ("CNF", world.seats[0])
    assert {r.passenger_id for r in held_rows(world.run.run_id, world.seats[0])} == {
        pc.passenger_id
    }
    assert {r.status for r in held_rows(world.run.run_id, world.seats[0])} == {"BOOKED"}
    assert (pe.current_status, pe.current_position) == ("RAC", 3)
    assert (only_pax(d).current_status, only_pax(d).current_position) == ("RAC", 2)
    assert (only_pax(f).current_status, only_pax(f).current_position) == ("WL", 2)
    assert queue(world, "RAC") == [2, 3] and queue(world, "WL") == [2]
    assert [Booking.objects.get(pk=x.pk).booking_status for x in (c, d, e, f)] == [
        "CONFIRMED",
        "RAC",
        "RAC",
        "WAITLISTED",
    ]
    history = list(PromotionHistory.objects.order_by("promotion_id"))
    assert [(h.from_status, h.from_position, h.to_status) for h in history] == [
        ("RAC", 1, "CNF"),
        ("WL", 1, "RAC"),
    ]
    assert history[0].to_seat_id == world.seats[0]

    promoted = {(uid, ev) for uid, ev, _ in events if ev == "WAITLIST_PROMOTED"}
    assert promoted == {
        (world.users[2].pk, "WAITLIST_PROMOTED"),
        (world.users[4].pk, "WAITLIST_PROMOTED"),
    }
    assert (world.users[0].pk, "BOOKING_CANCELLED") in {(uid, ev) for uid, ev, _ in events}
    mailed = sorted(m.to[0] for m in mailoutbox)
    assert mailed == sorted([world.users[2].email, world.users[4].email])


def test_promotion_order_with_10_rac_20_wl_and_3_cancellations(world: Any) -> None:
    confirmed, queued = build_queue(world, [0, 1, 2], 10, [3 + (i % 15) for i in range(30)])
    pax_ids = [only_pax(b).passenger_id for b in queued]
    assert queue(world, "RAC") == list(range(1, 11)) and queue(world, "WL") == list(range(1, 21))

    for booking, user in zip(confirmed, (0, 1, 2), strict=True):
        cancel_passengers(world.users[user], booking.pnr)

    cnf = BookingPassenger.objects.filter(passenger_id__in=pax_ids, current_status="CNF")
    assert sorted(p.passenger_id for p in cnf) == pax_ids[:3]  # RAC 1, 2, 3 in order
    assert [BookingPassenger.objects.get(pk=pax_ids[i]).seat_id for i in range(3)] == world.seats[
        :3
    ]
    assert queue(world, "RAC") == list(range(4, 14)) and queue(world, "WL") == list(range(4, 21))
    new_rac = [BookingPassenger.objects.get(pk=pax_ids[10 + i]) for i in range(3)]
    assert [(p.current_status, p.current_position) for p in new_rac] == [
        ("RAC", 11),
        ("RAC", 12),
        ("RAC", 13),
    ]
    assert [(h.from_status, h.from_position, h.to_status) for h in PromotionHistory.objects.order_by("promotion_id")] == [
        ("RAC", 1, "CNF"), ("WL", 1, "RAC"), ("RAC", 2, "CNF"), ("WL", 2, "RAC"), ("RAC", 3, "CNF"), ("WL", 3, "RAC"),
    ]  # fmt: skip
    assert Booking.objects.get(pk=queued[0].pk).booking_status == "CONFIRMED"
    assert Booking.objects.get(pk=queued[10].pk).booking_status == "RAC"
    assert Booking.objects.get(pk=queued[13].pk).booking_status == "WAITLISTED"


def test_two_promotion_workers_never_promote_the_same_passenger(
    world: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        cancel_module, "_queue_promotion", lambda info: None
    )  # we run workers by hand
    confirmed, queued = build_queue(world, [0, 1, 2], 10, [3 + (i % 15) for i in range(30)])
    ids = []
    for booking, user in zip(confirmed, (0, 1, 2), strict=True):
        result = cancel_passengers(world.users[user], booking.pnr)
        ids.append(result.passengers[0].cancellation_id)
    assert PromotionHistory.objects.count() == 0

    results = run_in_threads(
        [lambda i=i: promote_after_release(world.run.run_id, "SL", "GN", ids[0]) for i in range(2)]
    )
    assert all(not isinstance(r, Exception) for r in results), results
    assert sorted(len(r) for r in results) == [
        0,
        6,
    ]  # one worker did everything, the other found nothing
    history = list(PromotionHistory.objects.all())
    pairs = [(h.passenger_id, h.to_status) for h in history]
    assert len(history) == 6 and len(set(pairs)) == 6  # nobody promoted twice to the same status
    assert queue(world, "RAC") == list(range(4, 14))
    assert (
        BookingPassenger.objects.filter(
            current_status="CNF", booking__user__in=world.users[3:]
        ).count()
        == 3
    )


def test_promotion_skips_a_passenger_whose_range_does_not_fit(world: Any) -> None:
    """RAC 1 wants A>D but only a seat for B>C is free; RAC 2 (B>C) is promoted without overtaking."""
    block_others(world, [world.seats[0]])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=5)
    # the only open seat is booked A>B by someone, so it is free for B>D only
    SeatSegmentInventory.objects.filter(seat_id=world.seats[0], segment_no=1).update(
        status="BLOCKED"
    )
    long_trip = create_waitlisted_booking(
        world.users[2],
        run_id=world.run.run_id,
        from_station="HSA",
        to_station="HSD",
        class_code="SL",
        passengers=pax(1),
    )
    short_trip = create_waitlisted_booking(
        world.users[3],
        run_id=world.run.run_id,
        from_station="HSB",
        to_station="HSC",
        class_code="SL",
        passengers=pax(1),
    )
    assert BookingPassenger.objects.get(booking=long_trip, pax_seq=1).current_position == 1
    assert only_pax(short_trip).current_position == 2
    cancellation = Cancellation.objects.create(
        booking=long_trip, passenger=BookingPassenger.objects.create(
            booking=long_trip, pax_seq=9, name="x", age=30, gender="M", booking_status="RAC",
            current_status="CAN", fare=1,
        ), cancelled_by=world.users[0], status_before="CNF",
    )  # fmt: skip
    promos = promote_after_release(world.run.run_id, "SL", "GN", cancellation.cancellation_id)
    assert [(x.from_position, x.to_status) for x in promos] == [(2, "CNF")]
    assert (
        BookingPassenger.objects.get(booking=long_trip, pax_seq=1).current_status == "RAC"
        and only_pax(short_trip).current_status == "CNF"
    )
    assert only_pax(short_trip).seat_id == world.seats[0]


# --- charting ---------------------------------------------------------------------------------------------------------
def test_chart_drops_waitlist_and_refunds_full_fare(world: Any) -> None:
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=1)
    rac, wl1, wl2 = (wl_booking(world, u, paid=True) for u in (0, 1, 2))
    assert [only_pax(b).current_status for b in (rac, wl1, wl2)] == ["RAC", "WL", "WL"]

    departs = departure_at(world.run, 1)
    with pytest.raises(Conflict) as early:
        prepare_chart(world.run.run_id, now=departs - timedelta(hours=10))
    assert early.value.code == "CHART_TOO_EARLY"
    with pytest.raises(Conflict) as late:
        prepare_chart(world.run.run_id, now=departs + timedelta(minutes=1))
    assert late.value.code == "RUN_DEPARTED"

    result = prepare_chart(world.run.run_id, now=departs - timedelta(hours=3))
    assert (result.dropped, result.refunds, result.already_charted) == (2, 2, False)
    run = TrainRun.objects.get(pk=world.run.pk)
    assert run.run_status == "CHARTED" and run.chart_prepared and run.chart_prepared_at is not None
    assert queue(world, "WL") == [] and queue(world, "RAC") == [1]
    assert only_pax(rac).current_status == "RAC"  # RAC stays RAC
    for b in (wl1, wl2):
        assert Booking.objects.get(pk=b.pk).booking_status == "CHART_DROPPED"
        assert only_pax(b).current_status == "CAN"
    refunds = list(Refund.objects.order_by("refund_id"))
    assert [(r.refund_amount, r.cancellation_charge, r.status) for r in refunds] == [
        (Decimal("185.00"), Decimal("0.00"), "PROCESSED")
    ] * 2
    assert set(Cancellation.objects.values_list("reason", flat=True)) == {"CHART_DROPPED"}

    again = prepare_chart(world.run.run_id, now=departs - timedelta(hours=3))
    assert again.already_charted and Refund.objects.count() == 2
    with pytest.raises(Conflict) as exc:
        cancel_passengers(world.users[0], rac.pnr)
    assert exc.value.code == "CHART_PREPARED"


def test_prepare_chart_command_with_force(world: Any, capsys: Any) -> None:
    block_others(world, [])
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=0)
    wl_booking(world, 0, paid=True)
    call_command("prepare_chart", "--run-id", str(world.run.run_id), "--force")
    assert "dropped 1 WL passenger(s), 1 refund(s)" in capsys.readouterr().out
    assert Payment.objects.filter(status="REFUNDED").exists()


# --- API ---------------------------------------------------------------------------------------------------------------------
def test_cancel_and_preview_api(world: Any) -> None:
    booking = confirm_seat(world, 0, world.seats[0])
    pid = only_pax(booking).passenger_id
    owner, other, anon = client_for(world.users[0]), client_for(world.users[1]), client_for(None)
    clerk = client_for(
        User.objects.create_user(
            "clerk@w.test",
            "Kv7rail-Ticket",
            full_name="C",
            mobile="9876543210",
            gender="M",
            role_code="CLERK",
        )
    )
    base = f"/api/v1/booking/bookings/{booking.pnr}"

    assert anon.get(f"{base}/cancel-preview/").status_code == 401
    assert other.get(f"{base}/cancel-preview/").status_code == 403
    assert other.post(f"{base}/cancel/", {}, format="json").status_code == 403
    preview = owner.get(f"{base}/cancel-preview/", {"passenger_ids": str(pid)}).json()
    assert preview[0]["rule"] == "OVER_48H" and Decimal(preview[0]["refund_amount"]) == Decimal(
        "65.00"
    )
    assert owner.get(f"{base}/cancel-preview/", {"passenger_ids": "x"}).status_code == 400

    bad = owner.post(f"{base}/cancel/", {"passenger_ids": [10**9]}, format="json")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_PASSENGERS"
    ok = clerk.post(
        f"{base}/cancel/", {"reason": "counter request"}, format="json"
    )  # staff may cancel
    assert ok.status_code == 200
    body = ok.json()
    assert body["booking_status"] == "CANCELLED" and body["passengers"][0]["status_before"] == "CNF"
    assert Decimal(body["passengers"][0]["refund_amount"]) == Decimal("65.00")
    assert Cancellation.objects.get().cancelled_by.email == "clerk@w.test"
    again = owner.post(f"{base}/cancel/", {}, format="json")
    assert again.status_code == 422 and again.json()["error"]["code"] == "NOTHING_TO_CANCEL"

    TrainRun.objects.filter(pk=world.run.pk).update(run_status="CHARTED")
    other_booking = confirm_seat_after_chart(world)
    assert other_booking is None  # holds are refused once charted (RUN_NOT_OPEN)


def confirm_seat_after_chart(world: Any) -> None:
    from apps.core.exceptions import Conflict as C

    with pytest.raises(C) as exc:
        hold(world, 3, [world.seats[9]])
    assert exc.value.code == "RUN_NOT_OPEN"
    return None
