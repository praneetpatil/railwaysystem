"""Inventory business logic: creating/opening runs, seat maps, blocking seats.

Every change to ``seat_segment_inventory`` here locks the rows (``FOR UPDATE`` in
``(seat_id, segment_no)`` order) and is logged in ``audit_log``.
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.catalog.models import Quota, Train, TrainCoachComposition, TrainRoute
from apps.catalog.services.availability import invalidate
from apps.concurrency.models import AuditLog
from apps.core.enums import RunStatus, SeatStatus
from apps.core.exceptions import Conflict, NotFound, ValidationFailed
from apps.inventory.models import (
    ClassAvailability,
    RouteSegment,
    RunCoach,
    Seat,
    SeatSegmentInventory,
    TrainRun,
)
from apps.realtime import publish

IST = ZoneInfo("Asia/Kolkata")

_INSERT_SEATS_SQL = """
INSERT INTO seats (run_coach_id, berth_no, berth_type, compartment_no)
SELECT rc.run_coach_id, bl.berth_no, bl.berth_type, bl.compartment_no
FROM run_coaches rc
JOIN berth_layouts bl ON bl.coach_type_id = rc.coach_type_id
WHERE rc.run_id = %s
"""

#: One INSERT ... SELECT: a row per (seat, segment) of the run. Idempotent.
_INSERT_SSI_SQL = """
INSERT INTO seat_segment_inventory (seat_id, segment_no, run_id, class_code, quota_code)
SELECT s.seat_id, rs.segment_no, rc.run_id, ct.class_code, s.quota_code
FROM run_coaches rc
JOIN coach_types ct ON ct.coach_type_id = rc.coach_type_id
JOIN seats s ON s.run_coach_id = rc.run_coach_id
JOIN route_segments rs ON rs.run_id = rc.run_id
WHERE rc.run_id = %s
ON CONFLICT (seat_id, segment_no) DO NOTHING
"""


# --- runs -----------------------------------------------------------------------------------
@transaction.atomic
def create_run(train_no: str, journey_date: date) -> TrainRun:
    """Create a SCHEDULED run with segments, coaches, seats and class availability.

    Seat-segment inventory rows are added later by :func:`open_run`.

    Raises:
        NotFound: unknown train.
        Conflict: a run already exists for that train and date.
        ValidationFailed: the train has no route or no coach composition.
    """
    try:
        train = Train.objects.get(pk=train_no)
    except Train.DoesNotExist as exc:
        raise NotFound(f"Train {train_no} not found.") from exc
    if TrainRun.objects.filter(train=train, journey_date=journey_date).exists():
        raise Conflict(f"A run for {train_no} on {journey_date} already exists.", code="RUN_EXISTS")

    stops = list(TrainRoute.objects.filter(train=train).order_by("stop_seq"))
    composition = list(
        TrainCoachComposition.objects.filter(train=train)
        .select_related("coach_type__travel_class")
        .order_by("position_no")
    )
    if len(stops) < 2 or not composition:
        raise ValidationFailed(
            f"Train {train_no} needs a route and a coach composition.", code="TRAIN_INCOMPLETE"
        )

    gn_days = Quota.objects.get(pk="GN").opens_days_before
    opens_at = datetime.combine(journey_date - timedelta(days=gn_days), time(8, 0), tzinfo=IST)
    run = TrainRun.objects.create(train=train, journey_date=journey_date, booking_opens_at=opens_at)

    RouteSegment.objects.bulk_create(
        RouteSegment(
            run=run, segment_no=a.stop_seq, from_station_id=a.station_id, to_station_id=b.station_id
        )
        for a, b in zip(stops, stops[1:], strict=False)
    )
    RunCoach.objects.bulk_create(
        RunCoach(run=run, coach_label=c.coach_label, coach_type_id=c.coach_type_id)
        for c in composition
    )
    with connection.cursor() as cur:
        cur.execute(_INSERT_SEATS_SQL, [run.run_id])

    seats_per_class: dict[str, int] = {}
    racs_per_class: dict[str, int] = {}
    for c in composition:
        cls = c.coach_type.travel_class
        seats_per_class[cls.class_code] = (
            seats_per_class.get(cls.class_code, 0) + c.coach_type.total_berths
        )
        if cls.rac_allowed:
            racs_per_class[cls.class_code] = (
                racs_per_class.get(cls.class_code, 0) + cls.rac_per_coach
            )
    ClassAvailability.objects.bulk_create(
        ClassAvailability(
            run=run,
            travel_class_id=class_code,
            quota_id="GN",
            total_seats=total,
            rac_capacity=racs_per_class.get(class_code, 0),
        )
        for class_code, total in seats_per_class.items()
    )
    return run


@transaction.atomic
def open_run(run_id: int) -> TrainRun:
    """Open a SCHEDULED run for booking: create all seat-segment rows, set status OPEN.

    Idempotent: an already OPEN run is returned unchanged and the insert uses
    ``ON CONFLICT DO NOTHING``.

    Raises:
        NotFound: unknown run.
        Conflict: the run is CHARTED, DEPARTED or CANCELLED.
    """
    try:
        run = TrainRun.objects.select_for_update().get(pk=run_id)
    except TrainRun.DoesNotExist as exc:
        raise NotFound(f"Run {run_id} not found.") from exc
    if run.run_status == RunStatus.OPEN:
        return run
    if run.run_status != RunStatus.SCHEDULED:
        raise Conflict(
            f"Run {run_id} is {run.run_status}; only SCHEDULED runs can be opened.",
            code="RUN_NOT_SCHEDULED",
        )
    with connection.cursor() as cur:
        cur.execute(_INSERT_SSI_SQL, [run_id])
    run.run_status = RunStatus.OPEN
    run.save(update_fields=["run_status"])
    return run


def open_due_runs(days_ahead: int = 60, now: datetime | None = None) -> list[int]:
    """Open every SCHEDULED run whose booking window has started.

    A run is due when ``booking_opens_at <= now`` and it departs within ``days_ahead`` days.
    Returns the opened run ids.
    """
    now = now or timezone.now()
    horizon = timezone.localdate(now) + timedelta(days=days_ahead)
    due = TrainRun.objects.filter(
        run_status=RunStatus.SCHEDULED, booking_opens_at__lte=now, journey_date__lte=horizon
    ).order_by("run_id")
    opened: list[int] = []
    for run_id in due.values_list("run_id", flat=True):
        open_run(run_id)
        opened.append(run_id)
    return opened


# --- journey / seat map -------------------------------------------------------------------
def resolve_journey(run_id: int, from_code: str, to_code: str) -> tuple[int, int]:
    """Return ``(from_seq, to_seq)`` for station codes on a run, in one query.

    Raises:
        NotFound: unknown run.
        ValidationFailed: station not on the route, or wrong order.
    """
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT r1.stop_seq, r2.stop_seq
            FROM train_runs run
            LEFT JOIN train_routes r1 ON r1.train_no = run.train_no AND r1.station_code = %s
            LEFT JOIN train_routes r2 ON r2.train_no = run.train_no AND r2.station_code = %s
            WHERE run.run_id = %s
            """,
            [from_code, to_code, run_id],
        )
        row = cur.fetchone()
    if row is None:
        raise NotFound(f"Run {run_id} not found.")
    for code, seq in ((from_code, row[0]), (to_code, row[1])):
        if seq is None:
            raise ValidationFailed(
                f"This train does not stop at {code}.",
                code="STATION_NOT_ON_ROUTE",
                details={"station": code},
            )
    if row[0] >= row[1]:
        raise ValidationFailed(
            "Destination must come after the boarding station.",
            code="INVALID_STATION_ORDER",
            details={"from": from_code, "to": to_code},
        )
    return int(row[0]), int(row[1])


_COACHES_SQL = """
SELECT rc.run_coach_id, rc.coach_label, ct.class_code,
       (SELECT COUNT(*) FROM (
            SELECT i.seat_id
            FROM seats s JOIN seat_segment_inventory i ON i.seat_id = s.seat_id
            WHERE s.run_coach_id = rc.run_coach_id
              AND i.segment_no >= %(f)s AND i.segment_no < %(t)s
            GROUP BY i.seat_id
            HAVING bool_and(i.status = 'AVAILABLE') AND COUNT(*) = %(t)s - %(f)s
       ) free) AS available_count
FROM run_coaches rc JOIN coach_types ct ON ct.coach_type_id = rc.coach_type_id
WHERE rc.run_id = %(run)s AND (%(cls)s::text IS NULL OR ct.class_code = %(cls)s)
ORDER BY rc.run_coach_id
"""


def list_coaches(
    run_id: int, from_seq: int, to_seq: int, class_code: str | None = None
) -> list[dict[str, Any]]:
    """Coaches of a run with the number of berths free for the whole journey (one query)."""
    with connection.cursor() as cur:
        cur.execute(_COACHES_SQL, {"run": run_id, "f": from_seq, "t": to_seq, "cls": class_code})
        return [
            {
                "run_coach_id": r[0],
                "coach_label": r[1],
                "class_code": r[2],
                "available_count": r[3],
            }
            for r in cur.fetchall()
        ]


_SEATMAP_SQL = """
SELECT rc.coach_label, ct.class_code,
       s.seat_id, s.berth_no, s.berth_type, s.compartment_no, s.quota_code,
       CASE WHEN bool_or(i.status = 'BOOKED')  THEN 'BOOKED'
            WHEN bool_or(i.status = 'HELD')    THEN 'HELD'
            WHEN bool_or(i.status = 'BLOCKED') THEN 'BLOCKED'
            ELSE 'AVAILABLE' END AS status,
       MAX(h.expires_at) FILTER (WHERE i.status = 'HELD') AS hold_expires_at,
       COALESCE(bool_or(h.user_id = %(uid)s OR b.user_id = %(uid)s), FALSE) AS is_mine
FROM run_coaches rc
JOIN coach_types ct ON ct.coach_type_id = rc.coach_type_id
JOIN seats s ON s.run_coach_id = rc.run_coach_id
LEFT JOIN seat_segment_inventory i
       ON i.seat_id = s.seat_id AND i.segment_no >= %(f)s AND i.segment_no < %(t)s
LEFT JOIN seat_holds h ON h.hold_id = i.hold_id
LEFT JOIN booking_passengers p ON p.passenger_id = i.passenger_id
LEFT JOIN bookings b ON b.pnr = p.pnr
WHERE rc.run_id = %(run)s AND rc.run_coach_id = %(coach)s
GROUP BY rc.coach_label, ct.class_code, s.seat_id, s.berth_no, s.berth_type,
         s.compartment_no, s.quota_code
ORDER BY s.berth_no
"""


def get_seat_map(
    run_id: int,
    run_coach_id: int,
    from_seq: int,
    to_seq: int,
    user_id: int | None = None,
) -> dict[str, Any]:
    """Berths of one coach with their status for the journey ``from_seq -> to_seq``.

    Status: BOOKED if any segment is BOOKED, else HELD if any HELD, else BLOCKED if any
    BLOCKED, else AVAILABLE. One aggregated query.

    Raises:
        NotFound: the coach does not belong to the run.
    """
    with connection.cursor() as cur:
        cur.execute(
            _SEATMAP_SQL,
            {"run": run_id, "coach": run_coach_id, "f": from_seq, "t": to_seq, "uid": user_id},
        )
        rows = cur.fetchall()
    if not rows:
        raise NotFound(f"Coach {run_coach_id} not found on run {run_id}.")
    return {
        "run_id": run_id,
        "run_coach_id": run_coach_id,
        "coach_label": rows[0][0],
        "class_code": rows[0][1],
        "berths": [
            {
                "seat_id": r[2],
                "berth_no": r[3],
                "berth_type": r[4],
                "compartment_no": r[5],
                "quota_code": r[6],
                "status": r[7],
                "hold_expires_at": r[8],
                "is_mine": bool(r[9]),
            }
            for r in rows
        ],
    }


# --- blocking -----------------------------------------------------------------------------------
def _change_blocked(
    run_id: int,
    seat_ids: list[int],
    from_seq: int | None,
    to_seq: int | None,
    reason: str,
    actor: Any,
    *,
    expected: str,
    new: str,
    action: str,
) -> int:
    """Lock the rows, require ``expected`` status on all, switch to ``new``, audit, invalidate."""
    if not seat_ids:
        raise ValidationFailed("seat_ids must not be empty.", code="NO_SEATS_GIVEN")
    with transaction.atomic():
        txn_id = uuid.uuid4()
        with connection.cursor() as cur:
            cur.execute("SELECT set_config('rail.txn_id', %s, true)", [str(txn_id)])
            cur.execute("SET LOCAL lock_timeout = '5s'")
        rows_qs = SeatSegmentInventory.objects.filter(run_id=run_id, seat_id__in=seat_ids)
        if from_seq is not None and to_seq is not None:
            if from_seq >= to_seq:
                raise ValidationFailed("from_seq must be below to_seq.", code="INVALID_RANGE")
            rows_qs = rows_qs.filter(segment_no__gte=from_seq, segment_no__lt=to_seq)
        rows = list(rows_qs.select_for_update().order_by("seat_id", "segment_no"))
        found = {r.seat_id for r in rows}
        missing = sorted(set(seat_ids) - found)
        if missing:
            raise NotFound(
                "Some seats are not part of this run's inventory.",
                details={"seat_ids": missing},
            )
        wrong = [r for r in rows if r.status != expected]
        if wrong:
            raise Conflict(
                f"Only {expected} seat-segments can become {new}.",
                code="SEAT_STATE_CONFLICT",
                details={
                    "seat_ids": sorted({r.seat_id for r in wrong}),
                    "statuses": sorted({str(r.status) for r in wrong}),
                },
            )
        changed = rows_qs.filter(status=expected).update(status=new, version=F("version") + 1)
        if changed != len(rows):  # cannot happen while rows are locked; guard anyway
            raise Conflict("Seat state changed concurrently.", code="VERSION_CONFLICT")
        segs: dict[int, list[int]] = {}
        for r in rows:
            segs.setdefault(r.seat_id, []).append(r.segment_no)
        AuditLog.objects.bulk_create(
            AuditLog(
                txn_id=txn_id,
                actor_user_id=getattr(actor, "pk", None),
                entity_type="SEAT_SEGMENT",
                entity_id=f"seat:{seat_id}",
                action=action,
                old_value={"status": expected},
                new_value={"status": new, "reason": reason, "segments": sorted(s)},
            )
            for seat_id, s in segs.items()
        )
        classes = {r.class_code for r in rows}
        for cls in classes:
            transaction.on_commit(lambda c=cls: invalidate(run_id, c))  # type: ignore[misc]
        coach_of = dict(
            Seat.objects.filter(pk__in=list(segs)).values_list("seat_id", "run_coach_id")
        )
        block_events = [
            publish.SeatEvent(run_id, coach_of[sid], sid, min(g), max(g) + 1, str(new))
            for sid, g in segs.items()
        ]
        transaction.on_commit(lambda: publish.seat_batch(block_events))
    return changed


def block_seats(
    run_id: int,
    seat_ids: list[int],
    reason: str,
    actor: Any,
    from_seq: int | None = None,
    to_seq: int | None = None,
) -> int:
    """Block seats (AVAILABLE -> BLOCKED) for the whole run or a segment range.

    Returns the number of seat-segment rows changed.

    Raises:
        Conflict: any row is not AVAILABLE.
        NotFound: a seat is not in the run.
    """
    return _change_blocked(
        run_id, seat_ids, from_seq, to_seq, reason, actor,
        expected=SeatStatus.AVAILABLE, new=SeatStatus.BLOCKED, action="BLOCK",
    )  # fmt: skip


def unblock_seats(
    run_id: int,
    seat_ids: list[int],
    reason: str,
    actor: Any,
    from_seq: int | None = None,
    to_seq: int | None = None,
) -> int:
    """Unblock seats (BLOCKED -> AVAILABLE). Same rules as :func:`block_seats`."""
    return _change_blocked(
        run_id, seat_ids, from_seq, to_seq, reason, actor,
        expected=SeatStatus.BLOCKED, new=SeatStatus.AVAILABLE, action="UNBLOCK",
    )  # fmt: skip
