# ruff: noqa: E501, F811
"""Module 12 tests: auth middleware, consumers, publishing, commit-only delivery, ping/pong, idle."""

import asyncio
from datetime import UTC
from typing import Any

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.layers import channel_layers, get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.db import transaction
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.accounts.models import User
from apps.booking.services import confirm_booking, release_hold
from apps.booking.tests.test_confirm import pay  # noqa: F401
from apps.booking.tests.test_hold import (  # noqa: F401  (fixtures and helpers)
    hold,
    world,
)
from apps.core.exceptions import SeatTaken
from apps.payments import services as payment_services
from apps.realtime import consumers, publish
from apps.realtime.middleware import JwtAuthMiddleware
from apps.realtime.routing import websocket_urlpatterns

pytestmark = pytest.mark.django_db(transaction=True, databases=["default", "log"])

app = JwtAuthMiddleware(URLRouter(websocket_urlpatterns))
EVENTS = [
    "BOOKING_CONFIRMED",
    "HOLD_EXPIRED",
    "WAITLIST_PROMOTED",
    "PAYMENT_FAILED",
    "PAYMENT_REFUNDED",
    "BOOKING_CANCELLED",
]


@pytest.fixture(autouse=True)
def fresh_channel_layer() -> Any:
    channel_layers.backends.clear()  # a new in-memory layer per test (they are bound to an event loop)
    yield
    channel_layers.backends.clear()


def token(user: User) -> str:
    return str(AccessToken.for_user(user))  # type: ignore[arg-type]


def seatmap(
    world: Any, coach: int = 0, query: str = "from=HSA&to=HSD", tok: str | None = None
) -> WebsocketCommunicator:
    path = f"/ws/runs/{world.run.run_id}/coaches/{world.coaches[coach].run_coach_id}/?{query}"
    if tok:
        path += f"&token={tok}"
    return WebsocketCommunicator(app, path)


def me(tok: str | None) -> WebsocketCommunicator:
    return WebsocketCommunicator(app, "/ws/me/" + (f"?token={tok}" if tok else ""))


def run(coro: Any) -> Any:
    return async_to_sync(coro)()


# --- seat map: snapshot ------------------------------------------------------------------------------
def test_snapshot_on_connect_with_is_mine_for_authenticated_viewers(world: Any) -> None:
    h = hold(world, 0, [world.seats[0]])

    async def scenario() -> None:
        anon = seatmap(world)
        connected, _ = await anon.connect()
        assert connected
        snap = await anon.receive_json_from()
        assert snap["type"] == "snapshot" and isinstance(snap["version"], int)
        data = snap["data"]
        assert (data["coach_label"], data["from"], data["to"], data["class_code"]) == (
            "S1",
            "HSA",
            "HSD",
            "SL",
        )
        assert (data["from_seq"], data["to_seq"]) == (1, 4) and len(data["berths"]) == 72
        first = data["berths"][0]
        assert (
            first["status"] == "HELD"
            and first["hold_expires_at"] is not None
            and first["is_mine"] is False
        )
        assert all(b["status"] == "AVAILABLE" for b in data["berths"][1:])
        await anon.disconnect()

        owner = seatmap(world, tok=token(world.users[0]))
        await owner.connect()
        mine = (await owner.receive_json_from())["data"]["berths"][0]
        assert mine["is_mine"] is True and mine["seat_id"] == h.seats[0]["seat_id"]
        await owner.disconnect()

    run(scenario)


def test_bad_requests_get_an_error_then_a_close_code(world: Any) -> None:
    async def scenario() -> None:
        missing = seatmap(world, query="")
        assert (await missing.connect())[0]
        assert (await missing.receive_json_from())["code"] == "BAD_REQUEST"
        assert (await missing.receive_output(1)) == {"type": "websocket.close", "code": 4400}

        ghost = WebsocketCommunicator(
            app, f"/ws/runs/{world.run.run_id}/coaches/999999999/?from=HSA&to=HSD"
        )
        await ghost.connect()
        err = await ghost.receive_json_from()
        assert err["type"] == "error" and err["code"] == "NOT_FOUND"
        assert (await ghost.receive_output(1))["code"] == 4404

        off_route = seatmap(world, query="from=HSA&to=XXX")
        await off_route.connect()
        assert (await off_route.receive_json_from())["code"] == "STATION_NOT_ON_ROUTE"
        assert (await off_route.receive_output(1))["code"] == 4400

    run(scenario)


# --- seat map: live updates ---------------------------------------------------------------------------------
def test_updates_arrive_after_commit_batched_per_coach(world: Any) -> None:
    async def scenario() -> None:
        s1, s2 = seatmap(world, 0), seatmap(world, 1)
        for c in (s1, s2):
            assert (await c.connect())[0]
        v0 = (await s1.receive_json_from())["version"]
        await s2.receive_json_from()

        # one berth -> seat.update, only for its own coach
        h1 = await sync_to_async(hold)(world, 0, [world.seats[0]])
        up = await s1.receive_json_from()
        assert (
            up["type"] == "seat.update"
            and up["status"] == "HELD"
            and up["seat_id"] == h1.seats[0]["seat_id"]
        )
        assert (
            (up["from_seq"], up["to_seq"]) == (1, 4)
            and up["hold_expires_at"].startswith("20")
            and up["version"] > v0
        )
        assert "user" not in str(up)  # nobody is identified
        assert await s2.receive_nothing(0.3)

        # two berths of one coach in one transaction -> a single seat.batch
        await sync_to_async(hold)(world, 1, [world.seats[1], world.seats[2]])
        batch = await s1.receive_json_from()
        assert batch["type"] == "seat.batch" and {u["seat_id"] for u in batch["updates"]} == {
            world.seats[1],
            world.seats[2],
        }
        assert {u["version"] for u in batch["updates"]} == {batch["version"]} and {
            u["status"] for u in batch["updates"]
        } == {"HELD"}
        assert await s1.receive_nothing(0.3)

        # one hold touching two coaches -> one message per coach
        await sync_to_async(hold)(world, 2, [world.seats[3], world.seats[72]])
        assert (await s1.receive_json_from())["seat_id"] == world.seats[3]
        assert (await s2.receive_json_from())["seat_id"] == world.seats[72]

        # release -> AVAILABLE
        await sync_to_async(release_hold)(h1.hold.hold_id, world.users[0])
        freed = await s1.receive_json_from()
        assert (
            freed["type"] == "seat.update"
            and freed["status"] == "AVAILABLE"
            and freed["hold_expires_at"] is None
        )
        for c in (s1, s2):
            await c.disconnect()

    run(scenario)


def test_nothing_is_sent_for_failed_holds_or_rolled_back_transactions(world: Any) -> None:
    run_id, coach, seat = world.run.run_id, world.coaches[0].run_coach_id, world.seats[5]

    def failing_hold() -> str:
        hold(world, 0, [world.seats[6]])
        try:
            hold(world, 1, [world.seats[6]])
        except SeatTaken:
            return "taken"
        return "no error"

    def rolled_back() -> None:
        try:
            with transaction.atomic():
                transaction.on_commit(
                    lambda: publish.seat_changed(run_id, coach, seat, (1, 4), "BOOKED")
                )
                raise RuntimeError("boom")
        except RuntimeError:
            pass

    def committed() -> None:
        with transaction.atomic():
            transaction.on_commit(
                lambda: publish.seat_changed(run_id, coach, seat, (1, 4), "BOOKED")
            )

    async def scenario() -> None:
        c = seatmap(world)
        await c.connect()
        await c.receive_json_from()
        assert await sync_to_async(failing_hold)() == "taken"
        first = await c.receive_json_from()  # only the successful hold was announced
        assert first["seat_id"] == world.seats[6] and first["status"] == "HELD"
        assert await c.receive_nothing(0.3)  # the SEAT_TAKEN attempt announced nothing
        await sync_to_async(rolled_back)()
        assert await c.receive_nothing(0.3)
        await sync_to_async(committed)()
        assert (await c.receive_json_from())["status"] == "BOOKED"
        await c.disconnect()

    run(scenario)


# --- personal events ----------------------------------------------------------------------------------------------
def test_me_requires_authentication(world: Any) -> None:
    refresh = str(RefreshToken.for_user(world.users[0]))  # a refresh token is not an access token

    async def scenario() -> None:
        for tok in (None, "garbage", refresh):
            connected, code = await me(tok).connect()
            assert (connected, code) == (False, 4401)
        ok = me(token(world.users[0]))
        assert (await ok.connect())[0]
        await ok.disconnect()

    run(scenario)


def test_user_events_reach_only_their_user(world: Any) -> None:
    async def scenario() -> None:
        mine, other = me(token(world.users[0])), me(token(world.users[1]))
        await mine.connect()
        await other.connect()
        for ev in EVENTS:
            await sync_to_async(publish.user_event)(world.users[0].pk, ev, {"n": 1})
            msg = await mine.receive_json_from()
            assert (msg["type"], msg["event"], msg["payload"]) == (
                "user.event",
                ev,
                {"n": 1},
            ) and isinstance(msg["version"], int)
        assert await other.receive_nothing(0.3)
        await mine.disconnect()
        await other.disconnect()

    run(scenario)


def test_real_flows_notify_the_user(world: Any) -> None:
    def pay_and_confirm() -> str:
        h = hold(world, 0, [world.seats[0]])
        p = pay(h.hold.hold_id, h.fare_quote["total"])
        return str(confirm_booking(h.hold.hold_id, p.payment_id).pnr)

    def fail_payment() -> None:
        from apps.payments.models import Payment

        h = hold(world, 1, [world.seats[1]])
        p = Payment.objects.create(
            hold_id=h.hold.hold_id,
            amount="100.00",
            method="UPI",
            status="INITIATED",
            gateway_order_id="order_rt",
        )
        payment_services.handle_failed(p.payment_id, "declined")

    async def scenario() -> None:
        u0, u1, seats = me(token(world.users[0])), me(token(world.users[1])), seatmap(world)
        for c in (u0, u1, seats):
            await c.connect()
        await seats.receive_json_from()
        pnr = await sync_to_async(pay_and_confirm)()
        event = await u0.receive_json_from()
        assert (event["event"], event["payload"]) == ("BOOKING_CONFIRMED", {"pnr": pnr})
        assert [
            (m["status"])
            for m in [await seats.receive_json_from(), await seats.receive_json_from()]
        ] == ["HELD", "BOOKED"]

        await sync_to_async(fail_payment)()
        failed = await u1.receive_json_from()
        assert failed["event"] == "PAYMENT_FAILED" and failed["payload"]["reason"] == "declined"
        statuses = [(await seats.receive_json_from())["status"] for _ in range(2)]
        assert statuses == ["HELD", "AVAILABLE"]
        assert await u0.receive_nothing(0.3)
        for c in (u0, u1, seats):
            await c.disconnect()

    run(scenario)


# --- ping / pong and idle timeout -------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["me", "seatmap"])
def test_ping_pong(world: Any, kind: str) -> None:
    async def scenario() -> None:
        c = me(token(world.users[0])) if kind == "me" else seatmap(world)
        await c.connect()
        if kind == "seatmap":
            await c.receive_json_from()
        await c.send_json_to({"type": "ping"})
        pong = await c.receive_json_from()
        assert pong["type"] == "pong" and pong["ts"].startswith("20")
        await c.send_json_to({"type": "something-else"})  # unknown messages are ignored
        assert await c.receive_nothing(0.2)
        await c.disconnect()

    run(scenario)


def test_idle_sockets_are_closed_and_pings_keep_them_open(world: Any, settings: Any) -> None:
    settings.WS_IDLE_TIMEOUT_SECONDS = 1.0
    settings.WS_IDLE_CHECK_SECONDS = 0.2

    async def scenario() -> None:
        quiet, chatty = me(token(world.users[0])), me(token(world.users[1]))
        await quiet.connect()
        await chatty.connect()
        for _ in range(6):  # 6 x 0.4 s = 2.4 s, longer than the idle timeout
            await asyncio.sleep(0.4)
            await chatty.send_json_to({"type": "ping"})
            assert (await chatty.receive_json_from())["type"] == "pong"
        assert await quiet.receive_output(2) == {"type": "websocket.close", "code": 4408}
        await chatty.send_json_to({"type": "ping"})
        assert (await chatty.receive_json_from())["type"] == "pong"
        assert await chatty.receive_output(3) == {
            "type": "websocket.close",
            "code": 4408,
        }  # until it falls silent too

    run(scenario)


def test_connection_gauge(world: Any) -> None:
    async def scenario() -> None:
        before = consumers.connection_count()
        a, b = me(token(world.users[0])), seatmap(world)
        await a.connect()
        await b.connect()
        await b.receive_json_from()
        assert consumers.connection_count() == before + 2
        await a.disconnect()
        await b.disconnect()
        assert consumers.connection_count() == before

    run(scenario)


# --- middleware ---------------------------------------------------------------------------------------------------------------
def test_middleware_sets_user_or_anonymous(world: Any) -> None:
    seen: list[Any] = []

    async def inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        await receive()
        seen.append(scope["user"])
        await send({"type": "websocket.accept"})

    wrapped = JwtAuthMiddleware(inner)
    refresh = str(RefreshToken.for_user(world.users[0]))
    inactive = world.users[3]
    User.objects.filter(pk=inactive.pk).update(is_active=False)

    async def scenario() -> None:
        for query in (
            f"token={token(world.users[0])}",
            "token=nope",
            "",
            f"token={token(inactive)}",
            f"token={refresh}",
        ):
            comm = WebsocketCommunicator(wrapped, f"/ws/x/?{query}")
            await comm.connect()
            await comm.disconnect()

    run(scenario)
    assert seen[0].pk == world.users[0].pk
    assert all(isinstance(u, AnonymousUser) for u in seen[1:]), seen


def test_full_asgi_application_wiring(world: Any) -> None:
    from config.asgi import application

    async def scenario() -> None:
        c = WebsocketCommunicator(
            application,
            f"/ws/me/?token={token(world.users[0])}",
            headers=[(b"origin", b"http://localhost")],
        )
        assert (await c.connect())[0]
        await c.send_json_to({"type": "ping"})
        assert (await c.receive_json_from())["type"] == "pong"
        await c.disconnect()
        anon = WebsocketCommunicator(
            application, "/ws/me/", headers=[(b"origin", b"http://localhost")]
        )
        assert await anon.connect() == (False, 4401)

    run(scenario)


# --- publish module (no sockets) ---------------------------------------------------------------------------------------------
def test_versions_are_strictly_increasing() -> None:
    versions = [publish.next_version() for _ in range(1000)]
    assert versions == sorted(set(versions))


def test_publish_message_shapes_and_grouping() -> None:
    from datetime import datetime

    expires = datetime(2026, 12, 1, 10, 15, tzinfo=UTC)

    async def scenario() -> None:
        layer = get_channel_layer()
        a, b, u = await layer.new_channel(), await layer.new_channel(), await layer.new_channel()
        await layer.group_add("seatmap_1_10", a)
        await layer.group_add("seatmap_1_11", b)
        await layer.group_add("user_7", u)
        events = [
            publish.SeatEvent(1, 10, 100, 1, 4, "HELD", expires),
            publish.SeatEvent(1, 10, 101, 1, 4, "HELD", expires),
            publish.SeatEvent(1, 11, 200, 2, 3, "AVAILABLE"),
        ]
        await sync_to_async(publish.seat_batch)(events)
        batch = await layer.receive(a)
        assert batch["type"] == "seat.batch"
        assert [x["seat_id"] for x in batch["payload"]["updates"]] == [100, 101]
        assert batch["payload"]["updates"][0] == {
            "type": "seat.update", "seat_id": 100, "from_seq": 1, "to_seq": 4, "status": "HELD",
            "hold_expires_at": "2026-12-01T10:15:00+00:00", "version": batch["payload"]["version"],
        }  # fmt: skip
        single = await layer.receive(b)
        assert (
            single["type"] == "seat.update"
            and single["payload"]["hold_expires_at"] is None
            and single["payload"]["seat_id"] == 200
        )
        await sync_to_async(publish.user_event)(7, "HOLD_EXPIRED", {"hold_id": 5})
        msg = await layer.receive(u)
        assert (
            msg["type"] == "user.event"
            and msg["payload"]["event"] == "HOLD_EXPIRED"
            and msg["payload"]["payload"] == {"hold_id": 5}
        )
        assert set(publish.USER_EVENTS) == set(EVENTS)

    run(scenario)


def test_a_broken_channel_layer_never_breaks_the_caller(monkeypatch: Any) -> None:
    def broken() -> Any:
        raise ConnectionError("redis down")

    monkeypatch.setattr(publish, "get_channel_layer", broken)
    publish.seat_changed(1, 2, 3, (1, 2), "HELD")
    publish.user_event(1, "HOLD_EXPIRED")
