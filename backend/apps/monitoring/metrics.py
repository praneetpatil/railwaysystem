"""Prometheus metrics of the booking engine (exposed at ``/metrics``).

Counters and histograms are updated inline by the services; the gauges are refreshed by the
15-second ``snapshot_metrics`` job (and ``rail_ws_connections`` is read live). Series with a
known label set are created up front so every name is visible at ``/metrics`` from the start.

Metrics live in the process that records them; scraping the web process shows web traffic.
"""

from prometheus_client import Counter, Gauge, Histogram

from apps.core.enums import AbortReason, DeadlockSrc, Invariant, LockStrategy

HOLD_RESULTS = ("created", "replayed", "seat_taken", "no_seats", "rejected", "error")
BOOKING_STATUSES = ("CONFIRMED", "RAC", "WAITLISTED", "REGRET")
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

HOLD_TOTAL = Counter("rail_hold_total", "Seat hold attempts by result.", ["result"])
BOOKING_TOTAL = Counter("rail_booking_total", "Bookings created by status.", ["status"])
TXN_ABORT_TOTAL = Counter(
    "rail_txn_abort_total", "Aborted booking-path transactions.", ["reason", "strategy"]
)
DEADLOCK_TOTAL = Counter("rail_deadlock_total", "Deadlocks detected.", ["source"])
TXN_RETRY_TOTAL = Counter("rail_txn_retry_total", "Transaction retries.", ["strategy"])
INVARIANT_VIOLATION_TOTAL = Counter(
    "rail_invariant_violation_total", "New invariant violations.", ["code"]
)

HOLD_LATENCY = Histogram(
    "rail_hold_latency_seconds", "Seat hold latency.", ["strategy"], buckets=LATENCY_BUCKETS
)
BOOKING_LATENCY = Histogram(
    "rail_booking_latency_seconds", "Booking confirmation latency.", buckets=LATENCY_BUCKETS
)
LOCK_WAIT = Histogram(
    "rail_lock_wait_seconds", "Time spent waiting for inventory locks.", buckets=LATENCY_BUCKETS
)

ACTIVE_HOLDS = Gauge("rail_active_holds", "ACTIVE, unexpired seat holds.")
EXPIRED_ACTIVE_HOLDS = Gauge(
    "rail_expired_active_holds", "ACTIVE holds past their expiry (should stay 0)."
)
WL_BACKLOG = Gauge("rail_wl_backlog", "Waitlisted passengers by class.", ["class"])
WS_CONNECTIONS = Gauge("rail_ws_connections", "Open WebSocket connections in this process.")
ACTIVE_STRATEGY = Gauge(
    "rail_active_strategy",
    "1 for the active locking strategy / isolation.",
    ["strategy", "isolation"],
)


def _ws_count() -> float:
    from apps.realtime.consumers import connection_count

    return float(connection_count())


WS_CONNECTIONS.set_function(_ws_count)

for _result in HOLD_RESULTS:
    HOLD_TOTAL.labels(_result)
for _status in BOOKING_STATUSES:
    BOOKING_TOTAL.labels(_status)
for _reason in AbortReason.values:
    for _strategy in LockStrategy.values:
        TXN_ABORT_TOTAL.labels(_reason, _strategy)
for _source in DeadlockSrc.values:
    DEADLOCK_TOTAL.labels(_source)
for _strategy in LockStrategy.values:
    TXN_RETRY_TOTAL.labels(_strategy)
    HOLD_LATENCY.labels(_strategy)
for _code in Invariant.values:
    INVARIANT_VIOLATION_TOTAL.labels(_code)


def set_active_strategy(strategy: str, isolation: str) -> None:
    """Mark the active strategy / isolation pair with 1 and everything else with 0."""
    from apps.core.enums import Isolation

    for s in LockStrategy.values:
        for i in Isolation.values:
            ACTIVE_STRATEGY.labels(s, i).set(1 if (s, i) == (strategy, isolation) else 0)
