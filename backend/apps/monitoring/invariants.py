# ruff: noqa: E501
"""Invariant checker: proves the booking data is consistent (one SQL query per ``invariant_t``).

Every query returns ``(run_id, details jsonb)`` rows describing one violation. New violations are
stored in ``invariant_violations`` (one open row per code + run + details; volatile fields such
as ages are ignored), raise an alert (CRITICAL for DOUBLE_BOOKING and CNF_WITHOUT_SEAT, WARNING
otherwise) and increment ``rail_invariant_violation_total``. Open violations whose condition no
longer holds are marked resolved.

Deviations from the textbook rules, because of how this project models RAC:
* a BOOKED seat-segment may belong to a RAC passenger (the first passenger of a shared RAC
  berth owns its inventory); only CNF / RAC passengers may own BOOKED rows;
* a hold is "orphaned" only ``INVARIANT_HOLD_GRACE_SECONDS`` (45 s) after expiry, because the
  expiry job runs every 30 s.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any

from django.db import connection

from apps.monitoring import metrics
from apps.monitoring.alerts import hold_grace_seconds, raise_alert
from apps.monitoring.models import InvariantViolation

logger = logging.getLogger(__name__)

CRITICAL_CODES = frozenset({"DOUBLE_BOOKING", "CNF_WITHOUT_SEAT"})
#: ``details`` fields that change on every check and are not part of a violation's identity.
VOLATILE_DETAIL_KEYS = frozenset({"expired_since"})

QUERIES: dict[str, str] = {
    # two CNF passengers on one seat-segment, or a BOOKED row owned by nobody valid
    "DOUBLE_BOOKING": """
        SELECT s.run_id,
               jsonb_build_object('kind', 'TWO_CNF', 'seat', s.seat_id, 'segment', s.segment_no,
                                  'passengers', COUNT(*))
        FROM booking_passengers p
        JOIN bookings b ON b.pnr = p.pnr
        JOIN seat_segment_inventory s
          ON s.seat_id = p.seat_id AND s.segment_no >= b.from_seq AND s.segment_no < b.to_seq
        WHERE p.current_status = 'CNF'
        GROUP BY s.run_id, s.seat_id, s.segment_no
        HAVING COUNT(*) > 1
        UNION ALL
        SELECT s.run_id,
               jsonb_build_object('kind', 'BOOKED_WITHOUT_VALID_PASSENGER', 'seat', s.seat_id,
                                  'segment', s.segment_no, 'passenger', s.passenger_id,
                                  'passenger_status', p.current_status)
        FROM seat_segment_inventory s
        LEFT JOIN booking_passengers p ON p.passenger_id = s.passenger_id
        WHERE s.status = 'BOOKED'
          AND (p.passenger_id IS NULL OR p.current_status NOT IN ('CNF', 'RAC'))
    """,
    # counts per segment must add up, and the class counters must match the seats created
    "CAPACITY_MISMATCH": """
        SELECT run_id,
               jsonb_build_object('kind', 'SEGMENT_COUNTS', 'class', class_code, 'segment', segment_no,
                                  'accounted', available + held + booked + blocked,
                                  'capacity', capacity)
        FROM v_seat_availability
        WHERE available + held + booked + blocked <> capacity
        UNION ALL
        SELECT ca.run_id,
               jsonb_build_object('kind', 'CLASS_TOTAL', 'class', ca.class_code,
                                  'quota', ca.quota_code,
                                  'total_seats', ca.total_seats, 'seats', x.seats)
        FROM class_availability ca
        JOIN (SELECT run_id, class_code, quota_code, COUNT(DISTINCT seat_id) AS seats
              FROM seat_segment_inventory GROUP BY run_id, class_code, quota_code) x
          ON x.run_id = ca.run_id AND x.class_code = ca.class_code AND x.quota_code = ca.quota_code
        WHERE x.seats <> ca.total_seats
    """,
    # expired ACTIVE holds, and HELD rows whose hold is not ACTIVE
    "ORPHAN_HOLD": """
        SELECT h.run_id,
               jsonb_build_object('kind', 'ACTIVE_EXPIRED', 'hold', h.hold_id,
                                  'expired_since', now() - h.expires_at)
        FROM seat_holds h
        WHERE h.status = 'ACTIVE' AND h.expires_at < now() - make_interval(secs => %(grace)s)
        UNION ALL
        SELECT i.run_id,
               jsonb_build_object('kind', 'HELD_WITHOUT_ACTIVE_HOLD', 'hold', i.hold_id,
                                  'hold_status', h.status, 'rows', COUNT(*))
        FROM seat_segment_inventory i
        LEFT JOIN seat_holds h ON h.hold_id = i.hold_id
        WHERE i.status = 'HELD' AND (h.hold_id IS NULL OR h.status <> 'ACTIVE')
        GROUP BY i.run_id, i.hold_id, h.status
    """,
    # duplicate positions, positions out of enqueue order, WL promoted past an earlier waiter
    "WL_ORDER_BROKEN": """
        SELECT run_id,
               jsonb_build_object('kind', 'DUPLICATE_POSITION', 'class', class_code,
                                  'type', queue_type, 'position', queue_position)
        FROM waitlist_queue
        GROUP BY run_id, class_code, quota_code, queue_type, queue_position
        HAVING COUNT(*) > 1
        UNION ALL
        SELECT run_id,
               jsonb_build_object('kind', 'OUT_OF_ORDER', 'class', class_code, 'type', queue_type,
                                  'position', queue_position, 'passenger', passenger_id)
        FROM (SELECT run_id, class_code, queue_type, queue_position, passenger_id, enqueued_at,
                     LAG(enqueued_at) OVER (PARTITION BY run_id, class_code, quota_code, queue_type
                                            ORDER BY queue_position) AS prev_enqueued_at
              FROM waitlist_queue) q
        WHERE prev_enqueued_at > enqueued_at
        UNION ALL
        SELECT b.run_id,
               jsonb_build_object('kind', 'OVERTAKEN', 'promoted', ph.passenger_id,
                                  'promoted_from', ph.from_position, 'waiting', w.passenger_id,
                                  'waiting_position', w.queue_position)
        FROM promotion_history ph
        JOIN booking_passengers bp ON bp.passenger_id = ph.passenger_id
        JOIN bookings b ON b.pnr = bp.pnr
        JOIN waitlist_queue w
          ON w.run_id = b.run_id AND w.class_code = b.class_code AND w.quota_code = b.quota_code
         AND w.queue_type = 'WL' AND w.queue_position < ph.from_position
         AND w.enqueued_at < ph.promoted_at
        WHERE ph.from_status = 'WL' AND ph.promoted_at > now() - interval '1 day'
    """,
    # CNF passengers must own a seat and every segment of their journey
    "CNF_WITHOUT_SEAT": """
        SELECT b.run_id,
               jsonb_build_object('passenger', p.passenger_id, 'pnr', p.pnr, 'seat', p.seat_id,
                                  'booked_segments', COALESCE(x.n, 0),
                                  'expected_segments', b.to_seq - b.from_seq)
        FROM booking_passengers p
        JOIN bookings b ON b.pnr = p.pnr
        LEFT JOIN (SELECT passenger_id, COUNT(*) AS n FROM seat_segment_inventory
                   WHERE status = 'BOOKED' AND passenger_id IS NOT NULL
                   GROUP BY passenger_id) x ON x.passenger_id = p.passenger_id
        WHERE p.current_status = 'CNF'
          AND (p.seat_id IS NULL OR COALESCE(x.n, 0) <> b.to_seq - b.from_seq)
    """,
}


@dataclass
class CheckResult:
    """Outcome of :func:`run_all_checks`."""

    found: int
    new: int
    alerts: int = 0
    resolved: int = 0

    def as_dict(self) -> dict[str, int]:
        """Counts for task logs (``found`` and ``new``)."""
        return {"found": self.found, "new": self.new}


def _identity(details: dict[str, Any]) -> str:
    return json.dumps(
        {k: v for k, v in details.items() if k not in VOLATILE_DETAIL_KEYS},
        sort_keys=True,
        default=str,
    )


def _summary(code: str, details: dict[str, Any]) -> str:
    parts = ", ".join(f"{k}={v}" for k, v in details.items() if k != "expired_since")
    return f"{code}: {parts}"


def find_violations() -> dict[str, list[tuple[int | None, dict[str, Any]]]]:
    """Run the five queries; ``{code: [(run_id, details), ...]}`` (empty lists when clean)."""
    out: dict[str, list[tuple[int | None, dict[str, Any]]]] = {}
    with connection.cursor() as cur:
        for code, sql in QUERIES.items():
            cur.execute(sql, {"grace": hold_grace_seconds()})
            out[code] = [
                (run_id, details if isinstance(details, dict) else json.loads(details))
                for run_id, details in cur.fetchall()
            ]
    return out


def run_all_checks() -> CheckResult:
    """Check every invariant; record, alert and auto-resolve (see the module docstring)."""
    found = find_violations()
    result = CheckResult(found=sum(len(v) for v in found.values()), new=0)
    for code, rows in found.items():
        current = {(run_id, _identity(details)) for run_id, details in rows}
        open_rows = list(InvariantViolation.objects.filter(invariant_code=code, resolved=False))
        known = {(v.run_id, _identity(v.details)) for v in open_rows}
        for run_id, details in rows:
            key = (run_id, _identity(details))
            if key in known:
                continue
            known.add(key)
            violation = InvariantViolation.objects.create(
                invariant_code=code,
                run_id=run_id,
                details=json.loads(json.dumps(details, default=str)),
            )
            result.new += 1
            metrics.INVARIANT_VIOLATION_TOTAL.labels(code).inc()
            severity = "CRITICAL" if code in CRITICAL_CODES else "WARNING"
            if raise_alert(severity, "INVARIANT", _summary(code, details), str(violation.pk)):
                result.alerts += 1
        stale = [v.pk for v in open_rows if (v.run_id, _identity(v.details)) not in current]
        if stale:
            InvariantViolation.objects.filter(pk__in=stale).update(resolved=True)
            result.resolved += len(stale)
    if result.found:
        logger.error(
            "invariant violations",
            extra={"found": result.found, "new": result.new, "alerts": result.alerts},
        )
    return result
