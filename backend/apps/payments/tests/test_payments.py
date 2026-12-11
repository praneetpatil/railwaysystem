# ruff: noqa: E501, F811
"""Module 10 tests: orders, verification, webhooks, late payments, failures, refunds, gateways."""

import json
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.booking.models import Booking, SeatHold
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    held_rows,
    hold,
    pax,
    run_in_threads,
    world,
)
from apps.concurrency.models import TransactionLog
from apps.core.exceptions import DomainError
from apps.monitoring.models import Alert
from apps.payments import services
from apps.payments.gateway import FakeGateway, GatewayError, RazorpayGateway, to_paise
from apps.payments.models import Payment, Refund
from apps.payments.tasks import process_refund
from apps.realtime import publish

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])

GW = FakeGateway()


def client_for(user: Any) -> APIClient:
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    return c


def new_hold(world: Any, user: int = 0, seats: list[int] | None = None) -> Any:
    return hold(world, user, seats or [world.seats[user * 2], world.seats[user * 2 + 1]])


def order(world: Any, h: Any, user: int = 0, method: str = "UPI") -> dict[str, Any]:
    resp = client_for(world.users[user]).post(
        "/api/v1/payments/order/", {"hold_id": h.hold.hold_id, "method": method}, format="json"
    )
    assert resp.status_code == 201, resp.content
    return dict(resp.json())


def webhook_body(event: str, order_id: str, pay_id: str) -> bytes:
    return json.dumps(
        {"event": event, "payload": {"payment": {"entity": {
            "id": pay_id, "order_id": order_id, "error_description": "card declined"}}}}
    ).encode()  # fmt: skip


def post_webhook(body: bytes, *, signature: str | None = None, event_id: str | None = None) -> Any:
    headers = {
        "X-Razorpay-Signature": signature if signature is not None else GW.sign_webhook(body)
    }
    if event_id:
        headers["X-Razorpay-Event-Id"] = event_id
    return APIClient().post(
        "/api/v1/payments/webhook/", data=body, content_type="application/json", headers=headers
    )


@pytest.fixture
def events(monkeypatch: Any) -> list[tuple[int, str, dict[str, Any]]]:
    log: list[tuple[int, str, dict[str, Any]]] = []
    monkeypatch.setattr(
        publish, "user_event", lambda uid, ev, payload=None: log.append((uid, ev, payload or {}))
    )
    return log


# --- orders -------------------------------------------------------------------------------------------
def test_order_amount_in_paise_and_reuse(world: Any) -> None:
    h = new_hold(world)
    data = order(world, h)
    total = h.fare_quote["total"]
    assert data["amount_paise"] == int(total * 100) == to_paise(total)
    assert data["currency"] == "INR" and data["key_id"] == "rzp_test_fake"
    assert data["order_id"].startswith("fake_order_")
    assert data["prefill"] == {"name": "Holder 0", "email": "h0@hold.test", "contact": "9876543210"}
    payment = Payment.objects.get(pk=data["payment_id"])
    assert (payment.status, payment.amount, payment.method, payment.hold_id) == (
        "INITIATED",
        total,
        "UPI",
        h.hold.hold_id,
    )
    assert payment.gateway_order_id == data["order_id"] and payment.gateway_txn_ref is None
    again = order(world, h, method="CARD")
    assert again["payment_id"] == data["payment_id"] and again["order_id"] == data["order_id"]
    assert Payment.objects.count() == 1


def test_order_rules(world: Any) -> None:
    h = new_hold(world)
    base = {"hold_id": h.hold.hold_id, "method": "UPI"}
    assert client_for(None).post("/api/v1/payments/order/", base, format="json").status_code == 401
    assert (
        client_for(world.users[1]).post("/api/v1/payments/order/", base, format="json").status_code
        == 404
    )
    assert (
        client_for(world.users[0])
        .post("/api/v1/payments/order/", {**base, "hold_id": 10**9}, format="json")
        .status_code
        == 404
    )
    assert (
        client_for(world.users[0])
        .post("/api/v1/payments/order/", {**base, "method": "BARTER"}, format="json")
        .status_code
        == 400
    )

    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        created_at=timezone.now() - timedelta(minutes=9),
        expires_at=timezone.now() + timedelta(seconds=10),
    )
    soon = client_for(world.users[0]).post("/api/v1/payments/order/", base, format="json")
    assert soon.status_code == 409 and soon.json()["error"]["code"] == "HOLD_EXPIRING"
    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=1),
    )
    gone = client_for(world.users[0]).post("/api/v1/payments/order/", base, format="json")
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "HOLD_EXPIRED"
    assert Payment.objects.count() == 0


# --- verify ---------------------------------------------------------------------------------------------
def test_verify_confirms_the_booking(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    body = {
        "payment_id": o["payment_id"],
        "razorpay_order_id": o["order_id"],
        "razorpay_payment_id": "pay_abc123",
    }
    me, other = client_for(world.users[0]), client_for(world.users[1])
    bad = me.post(
        "/api/v1/payments/verify/", {**body, "razorpay_signature": "0" * 64}, format="json"
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_SIGNATURE"
    wrong_order = me.post(
        "/api/v1/payments/verify/",
        {
            **body,
            "razorpay_order_id": "order_x",
            "razorpay_signature": GW.sign("order_x", "pay_abc123"),
        },
        format="json",
    )
    assert wrong_order.json()["error"]["code"] == "ORDER_MISMATCH"
    sig = GW.sign(o["order_id"], "pay_abc123")
    assert (
        other.post(
            "/api/v1/payments/verify/", {**body, "razorpay_signature": sig}, format="json"
        ).status_code
        == 404
    )
    assert Payment.objects.get().status == "INITIATED" and Booking.objects.count() == 0

    ok = me.post("/api/v1/payments/verify/", {**body, "razorpay_signature": sig}, format="json")
    assert ok.status_code == 200
    d = ok.json()
    assert (
        d["payment_status"] == "SUCCESS"
        and d["booking_status"] == "CONFIRMED"
        and len(d["pnr"]) == 10
    )
    payment = Payment.objects.get()
    assert (
        payment.gateway_txn_ref == "pay_abc123"
        and payment.completed_at is not None
        and payment.booking_id == d["pnr"]
    )
    again = me.post("/api/v1/payments/verify/", {**body, "razorpay_signature": sig}, format="json")
    assert again.json()["pnr"] == d["pnr"] and Booking.objects.count() == 1


# --- webhook -----------------------------------------------------------------------------------------------
def test_webhook_rejects_bad_signature_and_payloads(world: Any) -> None:
    body = webhook_body("payment.captured", "order_x", "pay_x")
    bad = post_webhook(body, signature="deadbeef")
    assert bad.status_code == 422 or bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_SIGNATURE"
    missing = APIClient().post(
        "/api/v1/payments/webhook/", data=body, content_type="application/json"
    )
    assert missing.json()["error"]["code"] == "INVALID_SIGNATURE"
    garbage = b"not json"
    assert post_webhook(garbage).json()["error"]["code"] == "BAD_PAYLOAD"
    assert post_webhook(webhook_body("payment.captured", "order_unknown", "pay_x")).json() == {
        "status": "ignored"
    }
    assert post_webhook(webhook_body("refund.created", "order_x", "pay_x")).json() == {
        "status": "ignored"
    }
    assert Payment.objects.count() == 0


def test_webhook_captured_confirms_and_duplicate_changes_nothing(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    body = webhook_body("payment.captured", o["order_id"], "pay_w1")
    first = post_webhook(body, event_id="evt_1")
    assert first.status_code == 200 and first.json() == {"status": "processed"}
    booking = Booking.objects.get()
    assert booking.booking_status == "CONFIRMED" and Payment.objects.get().status == "SUCCESS"
    versions = [r.version for r in held_rows(world.run.run_id, world.seats[0])]
    dup = post_webhook(body, event_id="evt_1")
    assert dup.status_code == 200 and dup.json() == {"status": "duplicate"}
    replay = post_webhook(body, event_id="evt_2")  # a different event id for the same payment
    assert replay.json() == {"status": "processed"}
    assert Booking.objects.count() == 1 and Booking.objects.get().pnr == booking.pnr
    assert [r.version for r in held_rows(world.run.run_id, world.seats[0])] == versions
    assert (
        TransactionLog.objects.using("log").filter(txn_type="BOOK", status="COMMITTED").count() == 1
    )


def test_simultaneous_webhook_deliveries_confirm_once(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    body = webhook_body("payment.captured", o["order_id"], "pay_w2")
    sig = GW.sign_webhook(body)
    outcomes = run_in_threads(
        [lambda: services.handle_webhook(body, sig, "evt_race") for _ in range(4)]
    )
    assert sorted(outcomes) == ["duplicate", "duplicate", "duplicate", "processed"], outcomes
    assert Booking.objects.count() == 1


def test_concurrent_capture_handlers_without_redis_dedupe_confirm_once(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    results = run_in_threads(
        [lambda: services.handle_captured(o["payment_id"], "pay_w3") for _ in range(4)]
    )
    assert all(not isinstance(r, Exception) for r in results), results
    assert {r.pnr for r in results} == {Booking.objects.get().pnr} and Booking.objects.count() == 1


def test_webhook_failed_releases_the_hold(world: Any, events: list[Any]) -> None:
    h = new_hold(world)
    o = order(world, h)
    resp = post_webhook(webhook_body("payment.failed", o["order_id"], "pay_f1"), event_id="evt_f")
    assert resp.json() == {"status": "processed"}
    payment = Payment.objects.get()
    assert payment.status == "FAILED" and payment.completed_at is not None
    assert SeatHold.objects.get(pk=h.hold.hold_id).status == "RELEASED"
    for seat in h.seats:
        assert [r.status for r in held_rows(world.run.run_id, seat["seat_id"])] == ["AVAILABLE"] * 3
    log = TransactionLog.objects.using("log").filter(abort_reason="PAYMENT_FAILED")
    assert (
        log.count() == 1
        and log.get().status == "ABORTED"
        and log.get().request_id == h.hold.request_id
    )
    assert (world.users[0].pk, "PAYMENT_FAILED") in {(u, e) for u, e, _ in events}
    assert hold(world, 1, [h.seats[0]["seat_id"]]).created  # the berths are free again


def test_capture_after_failure_is_refunded(world: Any, events: list[Any]) -> None:
    h = new_hold(world)
    o = order(world, h)
    services.handle_failed(o["payment_id"])
    assert services.handle_captured(o["payment_id"], "pay_late") is None
    payment = Payment.objects.get()
    assert payment.status == "REFUNDED" and Refund.objects.get().reason == "HOLD_EXPIRED"
    assert Booking.objects.count() == 0


# --- late payment ------------------------------------------------------------------------------------------------
def test_payment_after_hold_expiry_is_refunded_and_seats_untouched(
    world: Any, events: list[Any]
) -> None:
    h = new_hold(world)
    o = order(world, h)
    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=5),
    )
    before = {
        s["seat_id"]: [
            (r.status, r.hold_id, r.version) for r in held_rows(world.run.run_id, s["seat_id"])
        ]
        for s in h.seats
    }

    resp = post_webhook(
        webhook_body("payment.captured", o["order_id"], "pay_late1"), event_id="evt_late"
    )
    assert resp.status_code == 200 and resp.json() == {"status": "processed"}
    payment = Payment.objects.get()
    assert payment.status == "REFUNDED" and payment.gateway_txn_ref == "pay_late1"
    refund = Refund.objects.get()
    assert refund.cancellation_id is None and refund.reason == "HOLD_EXPIRED"
    assert refund.refund_amount == payment.amount and refund.cancellation_charge == 0
    assert refund.status == "PROCESSED" and refund.processed_at is not None
    assert Booking.objects.count() == 0
    assert before == {
        s["seat_id"]: [
            (r.status, r.hold_id, r.version) for r in held_rows(world.run.run_id, s["seat_id"])
        ]
        for s in h.seats
    }
    log = TransactionLog.objects.using("log").filter(txn_type="BOOK")
    assert (
        log.count() == 1
        and log.get().status == "ABORTED"
        and log.get().abort_reason == "HOLD_EXPIRED"
    )
    assert (world.users[0].pk, "PAYMENT_REFUNDED") in {(u, e) for u, e, _ in events}

    assert (
        services.handle_captured(payment.payment_id, "pay_late1") is None
    )  # replays do nothing more
    assert Refund.objects.count() == 1


def test_late_payment_refund_is_retried_when_the_gateway_fails(
    world: Any, monkeypatch: Any
) -> None:
    class Broken:
        key_id = "x"

        def refund(self, payment_id: str, amount_paise: int) -> str:
            raise GatewayError("gateway down")

    h = new_hold(world)
    o = order(world, h)
    SeatHold.objects.filter(pk=h.hold.hold_id).update(
        created_at=timezone.now() - timedelta(minutes=20),
        expires_at=timezone.now() - timedelta(seconds=5),
    )
    monkeypatch.setattr(services, "get_gateway", lambda: Broken())
    assert services.handle_captured(o["payment_id"], "pay_late2") is None
    refund = Refund.objects.get()
    assert (
        refund.status == "PENDING" and Payment.objects.get().status == "SUCCESS"
    )  # money not returned yet
    assert run_refund_task(refund.refund_id, retries=5) == "FAILED"  # 5 retries used up
    assert Refund.objects.get().status == "FAILED"
    assert Alert.objects.filter(source="SYSTEM", ref_id=str(refund.refund_id)).count() == 1


# --- fake mode -----------------------------------------------------------------------------------------------------
def test_fake_mode_full_flow_and_webhook_replay(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    me = client_for(world.users[0])
    assert (
        client_for(world.users[1])
        .post(
            "/api/v1/payments/fake/complete/",
            {"payment_id": o["payment_id"], "outcome": "success"},
            format="json",
        )
        .status_code
        == 404
    )
    done = me.post(
        "/api/v1/payments/fake/complete/",
        {"payment_id": o["payment_id"], "outcome": "success"},
        format="json",
    )
    assert done.status_code == 200
    d = done.json()
    assert (
        d["payment_status"] == "SUCCESS"
        and d["booking_status"] == "CONFIRMED"
        and len(d["pnr"]) == 10
    )
    for seat in h.seats:
        assert [r.status for r in held_rows(world.run.run_id, seat["seat_id"])] == ["BOOKED"] * 3
    before = Booking.objects.get()
    ref = Payment.objects.get().gateway_txn_ref
    assert ref == f"fake_pay_{o['payment_id']}"

    replay = post_webhook(
        webhook_body("payment.captured", o["order_id"], ref), event_id="evt_replay"
    )
    assert replay.status_code == 200
    assert Booking.objects.count() == 1 and Booking.objects.get().pnr == before.pnr
    assert Payment.objects.get().status == "SUCCESS" and Refund.objects.count() == 0


def test_fake_mode_failure_releases_and_other_modes_hide_the_endpoint(
    world: Any, settings: Any
) -> None:
    h = new_hold(world)
    o = order(world, h)
    me = client_for(world.users[0])
    failed = me.post(
        "/api/v1/payments/fake/complete/",
        {"payment_id": o["payment_id"], "outcome": "fail"},
        format="json",
    )
    assert failed.json()["payment_status"] == "FAILED" and failed.json()["pnr"] is None
    assert SeatHold.objects.get(pk=h.hold.hold_id).status == "RELEASED"
    settings.PAYMENT_MODE = "razorpay"
    assert (
        me.post(
            "/api/v1/payments/fake/complete/",
            {"payment_id": o["payment_id"], "outcome": "success"},
            format="json",
        ).status_code
        == 404
    )


def test_fake_outcome_without_explicit_value_uses_the_configured_failure_rate(
    world: Any, settings: Any
) -> None:
    settings.FAKE_PAYMENT_FAIL_PCT = 100.0
    settings.FAKE_PAYMENT_DELAY_MS = 5
    h = new_hold(world)
    o = order(world, h)
    resp = client_for(world.users[0]).post(
        "/api/v1/payments/fake/complete/", {"payment_id": o["payment_id"]}, format="json"
    )
    assert resp.json()["payment_status"] == "FAILED"
    assert Payment.objects.get().simulated_delay_ms == 5


def run_refund_task(refund_id: int, retries: int) -> str:
    """Run the task body as the ``retries``-th attempt; "RETRY" if it asked to be retried."""
    from apps.payments.services import RefundError

    process_refund.push_request(retries=retries)
    try:
        return str(process_refund.run(refund_id))
    except RefundError:  # a direct call re-raises the error instead of scheduling a retry
        return "RETRY"
    finally:
        process_refund.pop_request()


# --- refund task ---------------------------------------------------------------------------------------------------------
def test_process_refund_success_marks_refunded(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    services.handle_captured(o["payment_id"], "pay_r1")
    payment = Payment.objects.get()
    refund = Refund.objects.create(
        payment=payment,
        cancellation=None,
        cancellation_charge=0,
        refund_amount=payment.amount,
        status="PENDING",
        reason="TEST",
    )
    assert process_refund.apply(args=[refund.refund_id]).get() == "PROCESSED"
    refund.refresh_from_db()
    payment.refresh_from_db()
    assert (
        refund.status == "PROCESSED"
        and refund.processed_at is not None
        and payment.status == "REFUNDED"
    )
    assert services.process_refund_now(refund.refund_id) == "PROCESSED"  # idempotent


def test_partial_refund_keeps_the_payment_successful(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    services.handle_captured(o["payment_id"], "pay_r2")
    payment = Payment.objects.get()
    refund = Refund.objects.create(
        payment=payment,
        cancellation=None,
        cancellation_charge=Decimal("50"),
        refund_amount=Decimal("100.00"),
        status="PENDING",
        reason="TEST",
    )
    services.process_refund_now(refund.refund_id)
    assert Payment.objects.get().status == "SUCCESS"


def test_process_refund_without_gateway_reference_fails_after_retries(world: Any) -> None:
    h = new_hold(world)
    o = order(world, h)
    payment = Payment.objects.get(pk=o["payment_id"])  # never captured: no gateway_txn_ref
    refund = Refund.objects.create(
        payment=payment,
        cancellation=None,
        cancellation_charge=0,
        refund_amount=payment.amount,
        status="PENDING",
        reason="TEST",
    )
    assert run_refund_task(refund.refund_id, retries=0) == "RETRY"
    assert run_refund_task(refund.refund_id, retries=5) == "FAILED"
    assert Refund.objects.get().status == "FAILED"
    assert Alert.objects.get(ref_id=str(refund.refund_id)).severity == "WARNING"


# --- gateways ---------------------------------------------------------------------------------------------------------------
def test_to_paise_rounds_half_up() -> None:
    assert (
        to_paise(Decimal("185.00")) == 18500
        and to_paise(Decimal("0.005")) == 1
        and to_paise(Decimal("99.994")) == 9999
    )


def test_fake_gateway_ids_signatures_and_refunds(world: Any) -> None:
    a, b = GW.create_order(100, "r1", {}), GW.create_order(100, "r2", {})
    assert (
        a.startswith("fake_order_")
        and b.startswith("fake_order_")
        and int(b.rsplit("_", 1)[1]) == int(a.rsplit("_", 1)[1]) + 1
    )
    sig = GW.sign("o", "p")
    assert (
        GW.verify_signature("o", "p", sig)
        and not GW.verify_signature("o", "p2", sig)
        and not GW.verify_signature("o", "p", "")
    )
    assert GW.verify_webhook(b"{}", GW.sign_webhook(b"{}")) and not GW.verify_webhook(b"{}", "bad")
    assert GW.refund("pay_1", 500) == "fake_rfnd_pay_1_500"


def test_razorpay_gateway_calls_the_sdk_with_paise(monkeypatch: Any) -> None:
    calls: dict[str, Any] = {}

    class Order:
        def create(self, data: dict[str, Any]) -> dict[str, str]:
            calls["order"] = data
            return {"id": "order_RZP1"}

    class Payment_:
        def refund(self, pid: str, data: dict[str, Any]) -> dict[str, str]:
            calls["refund"] = (pid, data)
            return {"id": "rfnd_1"}

    class Client:
        def __init__(self, auth: tuple[str, str]) -> None:
            calls["auth"] = auth
            self.order, self.payment = Order(), Payment_()

    import razorpay

    monkeypatch.setattr(razorpay, "Client", Client)
    gw = RazorpayGateway("rzp_test_k", "secret", "whsec")
    assert gw.create_order(18500, "hold-1", {"a": "b"}) == "order_RZP1"
    assert calls["auth"] == ("rzp_test_k", "secret")
    assert calls["order"] == {
        "amount": 18500,
        "currency": "INR",
        "receipt": "hold-1",
        "notes": {"a": "b"},
        "payment_capture": 1,
    }
    assert gw.refund("pay_9", 1234) == "rfnd_1" and calls["refund"] == ("pay_9", {"amount": 1234})
    import hashlib
    import hmac

    good = hmac.new(b"secret", b"order_A|pay_B", hashlib.sha256).hexdigest()
    assert gw.verify_signature("order_A", "pay_B", good) and not gw.verify_signature(
        "order_A", "pay_B", good[::-1]
    )
    body = b'{"x":1}'
    assert gw.verify_webhook(body, hmac.new(b"whsec", body, hashlib.sha256).hexdigest())
    assert not RazorpayGateway("k", "s", "").verify_webhook(body, "anything")


_ = (DomainError, threading, uuid)
