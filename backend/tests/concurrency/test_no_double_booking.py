"""Proof that no strategy ever double-books a berth (Module 15).

Three scenarios, each run against the real PostgreSQL with committed transactions and real
threads (a pool capped by ``MAX_WORKERS`` because PostgreSQL has 100 connections):

1. One seat, 200 attempts to hold *and* confirm it (fake payment) - for every strategy x every
   isolation level (12 combinations). Exactly 1 attempt wins; the other 199 fail cleanly.
2. Five seats, 200 attempts on overlapping ranges A>C, B>D, C>E - every strategy. A seat segment
   never belongs to two passengers.
3. A mixed storm of holds, confirmations, cancellations, RAC / waitlist bookings and promotions
   for 30 seconds - every strategy. No unexpected errors, no invariant violations.
"""

import random
import threading
import time
import uuid
from collections import Counter, defaultdict
from types import SimpleNamespace
from typing import Any

import pytest
from django.db import connection

from apps.booking.models import Booking, BookingPassenger
from apps.booking.services import create_hold, create_waitlisted_booking
from apps.concurrency.config import set_active_config
from apps.core.enums import Isolation, LockStrategy
from apps.core.exceptions import DomainError
from apps.monitoring.invariants import run_all_checks
from apps.payments import services as payment_services
from tests.conftest import run_attempts
from tests.factories import pax

pytestmark = [
    pytest.mark.django_db(transaction=True, databases=["default", "log"]),
    pytest.mark.slow,
]

STRATEGIES = LockStrategy.values
ISOLATIONS = Isolation.values
#: Failures a client may legitimately see when it loses a race.
CLEAN_FAILURES = {"SEAT_TAKEN", "NO_SEATS", "BUSY", "HOLD_EXPIRED", "CONFLICT", "HOLD_NOT_ACTIVE"}


def hold_and_confirm(world: SimpleNamespace, i: int, seat_ids: list[int], f: str, t: str) -> None:
    """Hold explicit seats, pay with the fake gateway, confirm. Raises DomainError when it loses."""
    user = world.users[i % len(world.users)]
    result = create_hold(
        user,
        run_id=world.run.run_id,
        from_station=f,
        to_station=t,
        class_code="SL",
        passengers=pax(len(seat_ids)),
        seat_ids=seat_ids,
    )
    order = payment_services.create_order(user, result.hold.hold_id, "UPI")
    booking = payment_services.handle_captured(order["payment_id"], f"pay_{uuid.uuid4().hex[:20]}")
    assert booking is not None


def assert_no_double_booking(world: SimpleNamespace) -> None:
    """Every seat segment has at most one passenger, and the invariant checker is silent."""
    rows = BookingPassenger.objects.exclude(current_status="CAN").exclude(seat__isnull=True)
    owners: dict[tuple[int, int], list[int]] = defaultdict(list)
    bookings = {b.pnr: b for b in Booking.objects.filter(run=world.run)}
    for p in rows.select_related("booking"):
        b = bookings.get(p.booking_id)
        if b is None:
            continue
        for segment in range(b.from_seq, b.to_seq):
            owners[(p.seat_id, segment)].append(p.passenger_id)
    doubles = {k: v for k, v in owners.items() if len(v) > 1}
    assert not doubles, f"double booked seat segments: {doubles}"

    with connection.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM (SELECT seat_id, segment_no FROM rail.seat_segment_inventory "
            "WHERE run_id = %s AND status = 'BOOKED' GROUP BY 1, 2 HAVING count(passenger_id) > 1) x",
            [world.run.run_id],
        )
        assert cur.fetchone()[0] == 0
    result = run_all_checks()
    assert result.found == 0, f"invariant checker found {result.found} violation(s)"


def summarize(outcomes: list[Any]) -> Counter[str]:
    return Counter(o.kind for o in outcomes)


# --- 1. one seat, 200 attempts, 4 strategies x 3 isolation levels ------------------------------------
@pytest.mark.parametrize("isolation", ISOLATIONS)
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_200_attempts_on_one_seat_exactly_one_wins(
    strategy: str, isolation: str, engine_world: SimpleNamespace
) -> None:
    set_active_config(strategy, isolation)
    w = engine_world
    seat = w.seats[0]
    outcomes = run_attempts(
        200, lambda i: hold_and_confirm(w, i, [seat], w.stations[0], w.stations[-1])
    )
    counts = summarize(outcomes)

    unexpected = [o.detail for o in outcomes if o.kind == "UNEXPECTED"]
    assert not unexpected, f"{strategy}/{isolation}: unexpected exceptions: {unexpected[:3]}"
    assert counts["OK"] == 1, f"{strategy}/{isolation}: {dict(counts)}"
    assert set(counts) - {"OK"} <= CLEAN_FAILURES, dict(counts)
    assert sum(counts.values()) == 200
    assert Booking.objects.filter(run=w.run).count() == 1
    assert_no_double_booking(w)


# --- 2. overlapping ranges ------------------------------------------------------------------------
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_overlapping_ranges_never_share_a_segment(
    strategy: str, engine_world: SimpleNamespace
) -> None:
    set_active_config(strategy, "READ_COMMITTED")
    w = engine_world
    a, b, c, d, e = w.stations
    ranges = [(a, c), (b, d), (c, e)]
    seats = w.seats[:5]
    rng = random.Random(15)
    plan = [(rng.choice(ranges), rng.choice(seats)) for _ in range(200)]

    outcomes = run_attempts(
        200, lambda i: hold_and_confirm(w, i, [plan[i][1]], plan[i][0][0], plan[i][0][1])
    )
    counts = summarize(outcomes)
    assert counts["UNEXPECTED"] == 0, [o.detail for o in outcomes if o.kind == "UNEXPECTED"][:3]
    assert set(counts) - {"OK"} <= CLEAN_FAILURES, dict(counts)
    # 5 seats x 4 segments = 20 segment-slots; every range needs 2, so at most 10 can win
    assert 1 <= counts["OK"] <= 10, dict(counts)
    assert_no_double_booking(w)


# --- 3. mixed storm ----------------------------------------------------------------------------------
STORM_SECONDS = 30
STORM_WORKERS = 12


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_mixed_hold_cancel_promote_storm(strategy: str, engine_world: SimpleNamespace) -> None:
    from django.db import connections

    from apps.waitlist.services import cancel_passengers

    set_active_config(strategy, "READ_COMMITTED")
    w = engine_world
    deadline = time.monotonic() + STORM_SECONDS
    stats: Counter[str] = Counter()
    unexpected: list[str] = []
    lock = threading.Lock()
    mine: dict[int, list[str]] = defaultdict(list)  # worker -> PNRs it can cancel

    def note(kind: str) -> None:
        with lock:
            stats[kind] += 1

    def worker(n: int) -> None:
        rng = random.Random(n)
        user = w.users[n]
        try:
            while time.monotonic() < deadline:
                action = rng.choice(["book", "book", "book", "waitlist", "cancel", "cancel"])
                try:
                    if action == "book":
                        f, t = sorted(rng.sample(range(5), 2))
                        res = create_hold(
                            user,
                            run_id=w.run.run_id,
                            from_station=w.stations[f],
                            to_station=w.stations[t],
                            class_code="SL",
                            passengers=pax(rng.randint(1, 3)),
                            auto_allocate=True,
                        )
                        order = payment_services.create_order(user, res.hold.hold_id, "UPI")
                        booking = payment_services.handle_captured(
                            order["payment_id"], f"pay_{uuid.uuid4().hex[:20]}"
                        )
                        if booking is not None:
                            mine[n].append(booking.pnr)
                            note("booked")
                    elif action == "waitlist":
                        booking = create_waitlisted_booking(
                            user,
                            run_id=w.run.run_id,
                            from_station=w.stations[0],
                            to_station=w.stations[-1],
                            class_code="SL",
                            passengers=pax(1),
                        )
                        mine[n].append(booking.pnr)
                        note("waitlisted")
                    elif mine[n]:
                        pnr = mine[n].pop(rng.randrange(len(mine[n])))
                        cancel_passengers(user, pnr)
                        note("cancelled")
                except DomainError as exc:
                    note(f"clean:{exc.code}")
        except Exception as exc:  # noqa: BLE001
            with lock:
                unexpected.append(repr(exc))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(STORM_WORKERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=STORM_SECONDS + 120)

    assert not unexpected, unexpected[:3]
    assert stats["booked"] > 0 and stats["cancelled"] > 0, dict(stats)
    assert_no_double_booking(w)
