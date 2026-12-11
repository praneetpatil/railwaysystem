# ruff: noqa: E501, F811
"""Module 8 tests: confirmation, RAC/WL bookings, bookings API, PNR status, e-ticket."""

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone
from django_redis import get_redis_connection
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.booking.models import Booking, BookingPassenger, SeatHold
from apps.booking.services import (
    confirm_booking,
    create_waitlisted_booking,
)
from apps.booking.services import ticket as ticket_module
from apps.booking.services.confirm import split_fare
from apps.booking.services.hold import pax_key, seat_lock_key
from apps.booking.services.ticket import pdf_engine_error, render_ticket_html
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    held_rows,
    hold,
    pax,
    run_in_threads,
    world,
)
from apps.concurrency.models import TransactionLog
from apps.core.exceptions import Conflict, DomainError, HoldExpired, NoSeatsAvailable
from apps.inventory.models import ClassAvailability, SeatSegmentInventory
from apps.payments.models import Payment
from apps.waitlist.models import WaitlistQueue

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])


def pay(hold_id: int, amount: Any, status: str = "SUCCESS") -> Payment:
    return Payment.objects.create(
        hold_id=hold_id, amount=amount, method="UPI", status=status,
        gateway_txn_ref=f"pay_{uuid.uuid4().hex[:20]}",
    )  # fmt: skip


def book(world: Any, user: int, n: int = 1, **kw: Any) -> Booking:
    return create_waitlisted_booking(
        world.users[user], run_id=world.run.run_id, from_station="HSA", to_station="HSD",
        class_code="SL", passengers=pax(n), **kw,
    )  # fmt: skip


def confirmed(world: Any, seats: list[int] | None = None, user: int = 0) -> Booking:
    h = hold(world, user, seats or [world.seats[0], world.seats[1]])
    p = pay(h.hold.hold_id, h.fare_quote["total"])
    return confirm_booking(h.hold.hold_id, p.payment_id)


# --- confirm ---------------------------------------------------------------------------------
def test_confirm_happy_path(world: Any, mailoutbox: Any) -> None:
    s1, s2 = world.seats[0], world.seats[1]
    h = hold(world, 0, [s1, s2])
    payment = pay(h.hold.hold_id, h.fare_quote["total"])
    booking = confirm_booking(h.hold.hold_id, payment.payment_id)

    assert len(booking.pnr) == 10 and booking.pnr.isdigit() and booking.pnr.startswith("41")
    assert booking.booking_status == "CONFIRMED" and booking.pax_count == 2
    assert booking.total_fare == h.fare_quote["total"] and booking.boarding_id == "HSA"
    assert booking.hold_id == h.hold.hold_id and booking.channel == "WEB"

    pax_rows = list(BookingPassenger.objects.filter(booking=booking).order_by("pax_seq"))
    assert [p.seat_id for p in pax_rows] == [s1, s2]
    assert {p.current_status for p in pax_rows} == {"CNF"} and {
        p.booking_status for p in pax_rows
    } == {"CNF"}
    assert sum(p.fare for p in pax_rows) == booking.total_fare
    for seat, bp in zip((s1, s2), pax_rows, strict=True):
        rows = held_rows(world.run.run_id, seat)
        assert [r.status for r in rows] == ["BOOKED"] * 3
        assert {r.passenger_id for r in rows} == {bp.passenger_id}
        assert all(r.hold_id is None and r.version == 2 for r in rows)  # held (+1), booked (+1)

    hold_row = SeatHold.objects.get(pk=h.hold.hold_id)
    assert hold_row.status == "CONVERTED" and hold_row.closed_at is not None
    payment.refresh_from_db()
    assert payment.booking_id == booking.pnr
    redis = get_redis_connection("default")
    assert not redis.exists(pax_key(h.hold.hold_id))
    assert not redis.exists(seat_lock_key(world.run.run_id, s1, 1, 4))
    log = TransactionLog.objects.using("log").get(txn_type="BOOK")
    assert log.status == "COMMITTED" and log.request_id == hold_row.request_id

    assert len(mailoutbox) == 1
    mail = mailoutbox[0]
    assert booking.pnr in mail.subject and mail.to == [world.users[0].email]
    assert len(mail.attachments) == (1 if pdf_engine_error() is None else 0)


def test_confirm_after_expiry_raises_and_changes_nothing(world: Any, mailoutbox: Any) -> None:
    seat = world.seats[2]
    h = hold(world, 0, [seat])
    p = pay(h.hold.hold_id, h.fare_quote["total"])
    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=1),
    )
    with pytest.raises(HoldExpired) as exc:
        confirm_booking(h.hold.hold_id, p.payment_id)
    assert exc.value.http_status == 410
    assert Booking.objects.count() == 0 and BookingPassenger.objects.count() == 0
    assert [r.status for r in held_rows(world.run.run_id, seat)] == ["HELD"] * 3
    assert SeatHold.objects.get(pk=h.hold.hold_id).status == "ACTIVE"
    assert Payment.objects.get(pk=p.pk).booking_id is None
    log = TransactionLog.objects.using("log").get(txn_type="BOOK")
    assert log.status == "ABORTED" and log.abort_reason == "HOLD_EXPIRED"
    assert mailoutbox == []


def test_double_confirm_returns_same_pnr_without_side_effects(world: Any, mailoutbox: Any) -> None:
    h = hold(world, 0, [world.seats[3]])
    p = pay(h.hold.hold_id, h.fare_quote["total"])
    first = confirm_booking(h.hold.hold_id, p.payment_id)
    again = confirm_booking(h.hold.hold_id, p.payment_id)
    assert first.pnr == again.pnr and Booking.objects.count() == 1
    assert len(mailoutbox) == 1
    assert {r.version for r in held_rows(world.run.run_id, world.seats[3])} == {2}


def test_confirm_rejects_wrong_or_unpaid_payment(world: Any) -> None:
    h1 = hold(world, 0, [world.seats[4]])
    h2 = hold(world, 1, [world.seats[5]])
    other = pay(h2.hold.hold_id, "100.00")
    unpaid = pay(h1.hold.hold_id, "100.00", status="INITIATED")
    for pid in (other.payment_id, unpaid.payment_id):
        with pytest.raises(Conflict) as exc:
            confirm_booking(h1.hold.hold_id, pid)
        assert exc.value.code == "PAYMENT_MISMATCH"
    assert Booking.objects.count() == 0


def test_split_fare_adds_up() -> None:
    parts = split_fare(Decimal("100.00"), 3)
    assert sum(parts) == Decimal("100.00") and parts == [
        Decimal("33.34"),
        Decimal("33.33"),
        Decimal("33.33"),
    ]


# --- RAC / waitlist -----------------------------------------------------------------------------------
def test_rac_pairs_share_a_berth(world: Any) -> None:
    booking = book(world, 0, 3)
    assert booking.booking_status == "RAC" and booking.hold_id is None
    ps = list(BookingPassenger.objects.filter(booking=booking).order_by("pax_seq"))
    assert [(p.current_status, p.current_position) for p in ps] == [
        ("RAC", 1),
        ("RAC", 2),
        ("RAC", 3),
    ]
    assert ps[0].seat_id == ps[1].seat_id and ps[2].seat_id not in (None, ps[0].seat_id)
    for owner, seat in ((ps[0], ps[0].seat_id), (ps[2], ps[2].seat_id)):
        rows = held_rows(world.run.run_id, seat)
        assert [r.status for r in rows] == ["BOOKED"] * 3 and {r.passenger_id for r in rows} == {
            owner.passenger_id
        }
    assert [
        (q.queue_type, q.queue_position) for q in WaitlistQueue.objects.order_by("queue_position")
    ] == [("RAC", 1), ("RAC", 2), ("RAC", 3)]
    avail = ClassAvailability.objects.get(run_id=world.run.run_id, travel_class_id="SL")
    assert (avail.next_rac_no, avail.next_wl_no, avail.version) == (4, 1, 1)


def test_rac_without_free_berth_has_no_seat_yet(world: Any) -> None:
    SeatSegmentInventory.objects.filter(run_id=world.run.run_id).update(status="BLOCKED")
    booking = book(world, 0, 2)
    ps = list(BookingPassenger.objects.filter(booking=booking).order_by("pax_seq"))
    assert booking.booking_status == "RAC"
    assert [p.current_position for p in ps] == [1, 2] and all(p.seat_id is None for p in ps)
    assert (
        SeatSegmentInventory.objects.filter(run_id=world.run.run_id)
        .exclude(status="BLOCKED")
        .count()
        == 0
    )


def test_wl_after_rac_then_regret(world: Any) -> None:
    ClassAvailability.objects.filter(run_id=world.run.run_id).update(rac_capacity=2, wl_limit=3)
    SeatSegmentInventory.objects.filter(run_id=world.run.run_id).update(status="BLOCKED")
    mixed = book(world, 0, 4)
    assert mixed.booking_status == "WAITLISTED"
    ps = list(BookingPassenger.objects.filter(booking=mixed).order_by("pax_seq"))
    assert [(p.current_status, p.current_position) for p in ps] == [
        ("RAC", 1),
        ("RAC", 2),
        ("WL", 1),
        ("WL", 2),
    ]
    with pytest.raises(NoSeatsAvailable) as exc:
        book(world, 1, 2)  # only 1 WL slot left
    assert exc.value.details["status"] == "REGRET"
    last = book(world, 1, 1)
    assert BookingPassenger.objects.get(booking=last).current_position == 3
    with pytest.raises(NoSeatsAvailable):
        book(world, 2, 1)


def test_waitlisted_booking_with_payment_sets_fare(world: Any) -> None:
    SeatSegmentInventory.objects.filter(run_id=world.run.run_id).update(status="BLOCKED")
    h = hold  # noqa: F841  (no hold exists for waitlisted bookings; use a stand-in hold row)
    from apps.booking.models import BookingRequest

    req = BookingRequest.objects.create(
        user=world.users[0],
        run=world.run,
        travel_class_id="SL",
        quota_id="GN",
        from_seq=1,
        to_seq=4,
        pax_count=1,
    )
    stand_in = SeatHold.objects.create(
        request=req,
        user=world.users[0],
        run=world.run,
        from_seq=1,
        to_seq=4,
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    payment = pay(stand_in.hold_id, "321.00")
    booking = book(world, 1, 1, payment_id=payment.payment_id)
    assert booking.total_fare == Decimal("321.00")
    assert Payment.objects.get(pk=payment.pk).booking_id == booking.pnr


def test_50_parallel_waitlisted_bookings_get_unique_sequential_positions(world: Any) -> None:
    SeatSegmentInventory.objects.filter(run_id=world.run.run_id).update(status="BLOCKED")
    users = [i % len(world.users) for i in range(50)]
    results = run_in_threads([lambda u=u: book(world, u, 1) for u in users])
    assert all(not isinstance(r, Exception) for r in results), [
        r for r in results if isinstance(r, Exception)
    ]
    rows = list(WaitlistQueue.objects.filter(run_id=world.run.run_id))
    rac = sorted(r.queue_position for r in rows if r.queue_type == "RAC")
    wl = sorted(r.queue_position for r in rows if r.queue_type == "WL")
    assert rac == list(range(1, 19)) and wl == list(range(1, 33))
    avail = ClassAvailability.objects.get(run_id=world.run.run_id, travel_class_id="SL")
    assert (avail.next_rac_no, avail.next_wl_no) == (19, 33)
    assert Booking.objects.count() == 50
    assert (
        TransactionLog.objects.using("log").filter(status="COMMITTED", txn_type="BOOK").count()
        == 50
    )


# --- bookings API -------------------------------------------------------------------------------------
def client_for(user: User | None) -> APIClient:
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


def test_list_and_detail_permissions(world: Any) -> None:
    booking = confirmed(world, user=0)
    owner, other = client_for(world.users[0]), client_for(world.users[1])
    staff = client_for(
        User.objects.create_user(
            "clerk@h.test",
            "Kv7rail-Ticket",
            full_name="C",
            mobile="9876543210",
            gender="M",
            role_code="CLERK",
        )
    )
    anon = client_for(None)

    listing = owner.get("/api/v1/booking/bookings/").json()
    assert listing["count"] == 1
    row = listing["results"][0]
    assert row["pnr"] == booking.pnr and row["from_station"] == "HSA" and row["to_station"] == "HSD"
    assert row["train_no"] == "99003" and row["booking_status"] == "CONFIRMED"
    assert row["passengers"] and row["passengers"][0]["status"].startswith("CNF")
    assert other.get("/api/v1/booking/bookings/").json()["count"] == 0
    assert owner.get("/api/v1/booking/bookings/", {"status": "cancelled"}).json()["count"] == 0
    assert (
        owner.get("/api/v1/booking/bookings/", {"status": "confirmed", "when": "upcoming"}).json()[
            "count"
        ]
        == 1
    )
    assert owner.get("/api/v1/booking/bookings/", {"when": "past"}).json()["count"] == 0

    detail = owner.get(f"/api/v1/booking/bookings/{booking.pnr}/")
    assert detail.status_code == 200
    d = detail.json()
    assert (
        d["from_station"]["code"] == "HSA"
        and d["to_station"]["name"] == "Hold HSD"
        and d["distance_km"] == 300
    )
    assert [p["status"] for p in d["passengers"]] == ["CNF", "CNF"]
    assert (
        d["passengers"][0]["seat_label"].startswith("S1/")
        and Decimal(d["total_fare"]) == booking.total_fare
    )
    assert other.get(f"/api/v1/booking/bookings/{booking.pnr}/").status_code == 403
    assert staff.get(f"/api/v1/booking/bookings/{booking.pnr}/").status_code == 200
    assert anon.get(f"/api/v1/booking/bookings/{booking.pnr}/").status_code == 401
    assert owner.get("/api/v1/booking/bookings/4199999999/").status_code == 404
    assert owner.get("/api/v1/booking/bookings/abc/").status_code == 404


def test_pnr_status_masks_names_for_everyone_but_owner_and_staff(world: Any) -> None:
    booking = confirmed(world, user=0)
    url = f"/api/v1/booking/pnr-status/{booking.pnr}/"
    anon = client_for(None).get(url)
    assert anon.status_code == 200
    rows = anon.json()
    assert [r["name"] for r in rows] == ["P***", "P***"] and rows[0]["booking_status"] == "CNF"
    assert rows[0]["current_status"].startswith("CNF S1/")
    assert [r["name"] for r in client_for(world.users[0]).get(url).json()] == ["Pax 0", "Pax 1"]
    assert [r["name"] for r in client_for(world.users[1]).get(url).json()] == ["P***", "P***"]
    admin = User.objects.create_user(
        "adm@h.test",
        "Kv7rail-Ticket",
        full_name="A",
        mobile="9876543210",
        gender="M",
        role_code="ADMIN",
    )
    assert client_for(admin).get(url).json()[0]["name"] == "Pax 0"
    assert client_for(None).get("/api/v1/booking/pnr-status/4100000099/").status_code == 404
    assert client_for(None).get("/api/v1/booking/pnr-status/12345/").status_code == 404


def test_pnr_status_is_throttled_to_30_per_minute(world: Any) -> None:
    c = client_for(None)
    codes = [c.get("/api/v1/booking/pnr-status/4100000099/").status_code for _ in range(31)]
    assert codes[:30] == [404] * 30 and codes[30] == 429
    last = c.get("/api/v1/booking/pnr-status/4100000099/")
    assert last.json()["error"]["code"] == "THROTTLED"


# --- e-ticket -------------------------------------------------------------------------------------------
def test_ticket_html_has_pnr_passengers_and_qr(world: Any) -> None:
    booking = confirmed(world)
    html = render_ticket_html(Booking.objects.select_related("run__train").get(pk=booking.pnr))
    assert booking.pnr in html and "Pax 0" in html and "Hold Express" in html
    assert "data:image/svg+xml" in html and "RailSeat" in html and "S1 / 1 / LB" in html


def test_ticket_endpoint_without_pdf_engine_returns_503(world: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(ticket_module, "pdf_engine_error", lambda: "GTK not installed")
    booking = confirmed(world)
    resp = client_for(world.users[0]).get(f"/api/v1/booking/bookings/{booking.pnr}/ticket.pdf")
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    assert (
        client_for(world.users[1])
        .get(f"/api/v1/booking/bookings/{booking.pnr}/ticket.pdf")
        .status_code
        == 403
    )


def test_ticket_pdf_endpoint(world: Any) -> None:
    if pdf_engine_error() is not None:
        pytest.skip(
            f"WeasyPrint needs the GTK/Pango runtime (see README, MSYS2 on Windows): {pdf_engine_error()}"
        )
    booking = confirmed(world)
    resp = client_for(world.users[0]).get(f"/api/v1/booking/bookings/{booking.pnr}/ticket.pdf")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")


_ = DomainError
