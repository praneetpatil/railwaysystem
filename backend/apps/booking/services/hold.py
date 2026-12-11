"""Seat holds: temporary reservation of berths for ``HOLD_TTL_SECONDS`` (default 10 min).

Redis (``seatlock:*`` keys, SET NX EX) is only a fast pre-filter; PostgreSQL stays the source
of truth. Every hold runs through ``concurrency.run_txn("HOLD", ...)``, locks the seat-segment
rows ``FOR UPDATE`` in ``(seat_id, segment_no)`` order and writes ``transaction_log``.
"""

import json
import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from time import perf_counter
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.utils import timezone
from django_redis import get_redis_connection
from redis.exceptions import RedisError

from apps.accounts.models import User
from apps.booking.models import BookingRequest, SeatHold, SeatHoldItem
from apps.booking.services.allocation import Candidate, Pax, allocate
from apps.catalog.models import Quota, TrainRoute
from apps.catalog.services.availability import get_availability, invalidate
from apps.catalog.services.fare import quote_fare
from apps.concurrency.services import STRATEGIES, SegmentRow, TxnContext, run_txn
from apps.core.enums import HoldStatus, RequestStatus, RunStatus, SeatStatus
from apps.core.exceptions import (
    Conflict,
    DomainError,
    HoldExpired,
    NoSeatsAvailable,
    NotFound,
    SeatTaken,
    ServiceUnavailable,
    ValidationFailed,
)
from apps.inventory.models import Seat, TrainRun
from apps.inventory.services import resolve_journey
from apps.monitoring import metrics
from apps.realtime import publish

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
MAX_PASSENGERS = 6
TATKAL_QUOTAS = frozenset({"TQ", "PT"})


@dataclass
class HoldResult:
    """Outcome of :func:`create_hold` / lookup."""

    hold: SeatHold
    created: bool
    seats: list[dict[str, Any]]
    fare_quote: dict[str, Any]
    passengers: list[dict[str, Any]]


# --- redis helpers -------------------------
def seat_lock_key(run_id: int, seat_id: int, from_seq: int, to_seq: int) -> str:
    """Redis pre-filter key for one seat and journey range."""
    return f"seatlock:{run_id}:{seat_id}:{from_seq}:{to_seq}"


def pax_key(hold_id: int) -> str:
    """Redis key holding the passengers of a hold (read by Module 8)."""
    return f"hold:{hold_id}:pax"


def _acquire_keys(keys: list[str], token: str, ttl: int, acquired: list[str]) -> list[int]:
    """SET NX every key; return indexes of keys that were already taken.

    If Redis is unreachable the pre-filter is skipped (PostgreSQL still protects the seats).
    """
    taken: list[int] = []
    try:
        redis = get_redis_connection("default")
        for i, key in enumerate(keys):
            if redis.set(key, token, nx=True, ex=ttl):
                acquired.append(key)
            elif redis.get(key) in (token, token.encode()):
                continue  # ours from an earlier attempt of the same transaction
            else:
                taken.append(i)
    except RedisError:
        logger.warning("redis unavailable: seat pre-filter skipped")
    return taken


def _release_keys(keys: list[str], token: str | None = None) -> None:
    """Delete keys (only those still carrying ``token`` when given); never raises."""
    try:
        redis = get_redis_connection("default")
        for key in keys:
            if token is None or redis.get(key) in (token, token.encode()):
                redis.delete(key)
    except RedisError:
        logger.warning("redis unavailable: could not delete seat keys")


# --- journey helpers -------------------------
def _stops(run: TrainRun, from_seq: int, to_seq: int) -> dict[int, tuple[int, int]]:
    """``{stop_seq: (distance_km, day_offset)}`` for the two stops."""
    return {
        seq: (km, off)
        for seq, km, off in TrainRoute.objects.filter(
            train_id=run.train_id, stop_seq__in=[from_seq, to_seq]
        ).values_list("stop_seq", "distance_km", "day_offset")
    }


def _check_quota_open(run: TrainRun, quota_code: str, boarding_day_offset: int) -> None:
    """Tatkal-type quotas only open ``opens_days_before`` days ahead at ``opens_at_time`` (IST)."""
    try:
        quota = Quota.objects.get(pk=quota_code)
    except Quota.DoesNotExist as exc:
        raise ValidationFailed(f"Unknown quota {quota_code}.", code="UNKNOWN_QUOTA") from exc
    if quota_code not in TATKAL_QUOTAS:
        return
    boarding_date = run.journey_date + timedelta(days=boarding_day_offset)
    opens = datetime.combine(
        boarding_date - timedelta(days=quota.opens_days_before),
        quota.opens_at_time or time(0, 0),
        tzinfo=IST,
    )
    if timezone.now() < opens:
        raise Conflict(
            f"{quota_code} booking opens at {opens.isoformat()}.",
            code="QUOTA_NOT_OPEN",
            details={"opens_at": opens.isoformat()},
        )


def _fare_quote(
    run: TrainRun, class_code: str, quota_code: str, distance_km: int, pax_count: int
) -> dict[str, Any]:
    """Per-passenger breakup and the total for the group (children pay full fare)."""
    one = quote_fare(
        train_type=run.train.train_type,
        class_code=class_code,
        quota_code=quota_code,
        distance_km=distance_km,
        on_date=run.journey_date,
    )
    return {
        "per_passenger": {
            "base": one.base,
            "reservation_fee": one.reservation_fee,
            "superfast_charge": one.superfast_charge,
            "tatkal_charge": one.tatkal_charge,
            "gst": one.gst,
            "total": one.total,
        },
        "pax_count": pax_count,
        "total": one.total * pax_count,
    }


# --- auto allocation -------------------------
_CANDIDATES_SQL = """
SELECT s.seat_id, rc.run_coach_id, s.berth_no, s.berth_type, s.compartment_no
FROM seats s JOIN run_coaches rc ON rc.run_coach_id = s.run_coach_id
WHERE rc.run_id = %(run)s AND s.seat_id IN (
    SELECT i.seat_id FROM seat_segment_inventory i
    WHERE i.run_id = %(run)s AND i.class_code = %(cls)s AND i.quota_code = %(quota)s
      AND i.segment_no >= %(f)s AND i.segment_no < %(t)s
    GROUP BY i.seat_id
    HAVING bool_and(i.status = 'AVAILABLE') AND COUNT(*) = %(t)s - %(f)s)
"""


def _auto_select(
    ctx: TxnContext,
    run_id: int,
    class_code: str,
    quota_code: str,
    from_seq: int,
    to_seq: int,
    pax: list[Pax],
) -> tuple[dict[int, int], list[SegmentRow]]:
    """Pick and lock seats for the group through the active strategy.

    Candidates are read without locks; only the chosen seats are then locked (with
    ``SKIP LOCKED`` where the strategy supports it - locking every candidate would make
    concurrent group holds see nothing). Seats that turned out not to be fully AVAILABLE are
    excluded and the choice is repeated.

    Raises:
        NoSeatsAvailable: not enough fully free berths (details carry RAC/WL numbers).
    """
    strategy = STRATEGIES[ctx.strategy]
    excluded: set[int] = set()
    for _ in range(5):
        with connection.cursor() as cur:
            cur.execute(
                _CANDIDATES_SQL,
                {"run": run_id, "cls": class_code, "quota": quota_code, "f": from_seq, "t": to_seq},
            )
            candidates = [
                Candidate(seat_id=r[0], coach_pos=r[1], berth_no=r[2], berth_type=r[3],
                          compartment_no=r[4])
                for r in cur.fetchall()
                if r[0] not in excluded
            ]  # fmt: skip
        plan = allocate(candidates, pax, quota_code)
        if plan is None:
            av = get_availability(run_id, class_code, quota_code, from_seq, to_seq)
            raise NoSeatsAvailable(details={"status": av.status, "rac": av.rac, "wl": av.wl})
        chosen = sorted(plan.values())
        rows = strategy.lock_segments(ctx, run_id, chosen, from_seq, to_seq, skip_locked=True)
        free: dict[int, int] = {}
        for r in rows:
            if r.status == SeatStatus.AVAILABLE:
                free[r.seat_id] = free.get(r.seat_id, 0) + 1
        lost = {s for s in chosen if free.get(s, 0) != to_seq - from_seq}
        if not lost:
            return plan, rows
        excluded |= lost
    raise SeatTaken(details={"seat_ids": []}, code="SEAT_TAKEN")


# --- create -------------------------
def _hold_result(exc: BaseException) -> str:
    """Label for ``rail_hold_total`` of a failed hold."""
    if isinstance(exc, SeatTaken):
        return "seat_taken"
    if isinstance(exc, NoSeatsAvailable):
        return "no_seats"
    return "rejected" if isinstance(exc, DomainError) else "error"


def _seat_details(seat_ids: list[int]) -> list[dict[str, Any]]:
    seats = Seat.objects.filter(pk__in=seat_ids).select_related("run_coach").order_by("seat_id")
    return [
        {"seat_id": s.seat_id, "label": s.label, "berth_type": s.berth_type,
         "coach_label": s.run_coach.coach_label}
        for s in seats
    ]  # fmt: skip


def _load_pax(hold_id: int) -> list[dict[str, Any]]:
    try:
        raw = get_redis_connection("default").get(pax_key(hold_id))
    except RedisError:
        return []
    return json.loads(raw) if raw else []


def _replay(key: uuid.UUID, user: User) -> HoldResult | None:
    """Return the hold created earlier with the same Idempotency-Key, if any."""
    req = BookingRequest.objects.filter(request_uuid=key).first()
    if req is None:
        return None
    if req.user_id != user.pk:
        raise Conflict("Idempotency-Key belongs to another user.", code="IDEMPOTENCY_KEY_REUSED")
    hold = SeatHold.objects.filter(request=req).first()
    if hold is None:
        raise Conflict("This request is still being processed.", code="REQUEST_IN_PROGRESS")
    return _result_for(hold, req, created=False)


def _result_for(hold: SeatHold, req: BookingRequest, *, created: bool) -> HoldResult:
    run = TrainRun.objects.select_related("train").get(pk=hold.run_id)
    stops = _stops(run, hold.from_seq, hold.to_seq)
    distance = stops[hold.to_seq][0] - stops[hold.from_seq][0]
    seat_ids = list(SeatHoldItem.objects.filter(hold=hold).values_list("seat_id", flat=True))
    return HoldResult(
        hold=hold,
        created=created,
        seats=_seat_details(seat_ids),
        fare_quote=_fare_quote(run, req.travel_class_id, req.quota_id, distance, req.pax_count),
        passengers=_load_pax(hold.hold_id),
    )


def create_hold(
    user: User,
    *,
    run_id: int,
    from_station: str,
    to_station: str,
    class_code: str,
    passengers: list[dict[str, Any]],
    quota_code: str = "GN",
    seat_ids: list[int] | None = None,
    auto_allocate: bool = False,
    idempotency_key: uuid.UUID | None = None,
) -> HoldResult:
    """Hold berths for ``HOLD_TTL_SECONDS``.

    Args:
        user: the passenger making the hold.
        run_id: the run (must be OPEN).
        from_station / to_station: station codes of the journey.
        class_code / quota_code: class and quota to hold in.
        passengers: 1-6 dicts with ``name``, ``age``, ``gender``, ``berth_preference``.
        seat_ids: explicit berths (one per passenger), or
        auto_allocate: let the system choose (exactly one of the two).
        idempotency_key: replays return the original hold with ``created=False``.

    Raises:
        ValidationFailed, NotFound, Conflict (run closed, quota not open, active hold exists),
        SeatTaken (409), NoSeatsAvailable (409, RAC/WL numbers in details).
    """
    n = len(passengers)
    if not 1 <= n <= MAX_PASSENGERS:
        raise ValidationFailed("Between 1 and 6 passengers are allowed.", code="BAD_PAX_COUNT")
    if bool(seat_ids) == bool(auto_allocate):
        raise ValidationFailed("Give either seat_ids or auto_allocate=true.", code="BAD_SELECTION")
    if seat_ids is not None and (len(seat_ids) != n or len(set(seat_ids)) != n):
        raise ValidationFailed(
            "seat_ids must be unique and match the number of passengers.", code="BAD_SEAT_COUNT"
        )

    try:
        run = TrainRun.objects.select_related("train").get(pk=run_id)
    except TrainRun.DoesNotExist as exc:
        raise NotFound(f"Run {run_id} not found.") from exc
    if run.run_status != RunStatus.OPEN:
        raise Conflict(f"Run {run_id} is not open for booking.", code="RUN_NOT_OPEN")
    from_seq, to_seq = resolve_journey(run_id, from_station, to_station)
    stops = _stops(run, from_seq, to_seq)
    _check_quota_open(run, quota_code, stops[from_seq][1])
    fare = _fare_quote(run, class_code, quota_code, stops[to_seq][0] - stops[from_seq][0], n)

    if idempotency_key is not None and (replayed := _replay(idempotency_key, user)):
        metrics.HOLD_TOTAL.labels("replayed").inc()
        return replayed

    ttl = settings.HOLD_TTL_SECONDS
    token = uuid.uuid4().hex
    acquired: list[str] = []
    cleanup: dict[str, Any] = {"pax_key": None}

    started = perf_counter()
    used = {"strategy": "unknown"}

    def work(ctx: TxnContext) -> tuple[SeatHold, list[int], dict[int, int]]:
        used["strategy"] = ctx.strategy
        # a. Redis pre-filter (explicit seats only; auto-allocation picks after locking)
        if seat_ids:
            keys = [seat_lock_key(run_id, s, from_seq, to_seq) for s in seat_ids]
            taken = _acquire_keys(keys, token, ttl, acquired)
            if taken:
                raise SeatTaken(details={"seat_ids": sorted(seat_ids[i] for i in taken)})

        # one active hold per user per run (serialised per user+run)
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"hold:{user.pk}:{run_id}"])
        existing = SeatHold.objects.filter(
            user=user, run_id=run_id, status=HoldStatus.ACTIVE, expires_at__gt=timezone.now()
        ).first()
        if existing is not None:
            raise Conflict(
                "You already have an active hold on this run.",
                code="ACTIVE_HOLD_EXISTS",
                details={"hold_id": existing.hold_id},
            )

        # b. the booking request every hold needs (request_uuid = Idempotency-Key)
        try:
            with transaction.atomic():
                req = BookingRequest.objects.create(
                    request_uuid=idempotency_key or uuid.uuid4(),
                    user=user, run_id=run_id, travel_class_id=class_code, quota_id=quota_code,
                    from_seq=from_seq, to_seq=to_seq, pax_count=n,
                    request_type="BOOK", channel="WEB", status=RequestStatus.PROCESSING,
                    worker_thread=threading.current_thread().name[:40], started_at=timezone.now(),
                )  # fmt: skip
        except IntegrityError as exc:
            raise Conflict(
                "A request with this Idempotency-Key is already being processed.",
                code="REQUEST_IN_PROGRESS",
            ) from exc
        ctx.request_id = req.request_id

        # c./d. lock and verify the seat-segment rows through the active strategy
        strategy = STRATEGIES[ctx.strategy]
        mapping: dict[int, int]
        if auto_allocate:
            pax = [
                Pax(index=i, age=int(p["age"]), berth_preference=p.get("berth_preference", "NONE"))
                for i, p in enumerate(passengers)
            ]
            mapping, rows = _auto_select(ctx, run_id, class_code, quota_code, from_seq, to_seq, pax)
            chosen = sorted(mapping.values())
        else:
            assert seat_ids is not None
            chosen = list(seat_ids)
            mapping = dict(enumerate(seat_ids))
            rows = strategy.lock_segments(ctx, run_id, chosen, from_seq, to_seq)
            present = {r.seat_id for r in rows}
            unknown = sorted(set(chosen) - present)
            if unknown:
                raise ValidationFailed(
                    "Some seats do not belong to this run.",
                    code="SEAT_NOT_IN_RUN",
                    details={"seat_ids": unknown},
                )
            bad = {
                r.seat_id
                for r in rows
                if r.status != SeatStatus.AVAILABLE
                or r.class_code != class_code
                or r.quota_code != quota_code
            }
            if bad or len(rows) != len(chosen) * (to_seq - from_seq):
                raise SeatTaken(details={"seat_ids": sorted(bad)})

        # e. hold, items, flip the rows to HELD (guarded; VersionConflict -> retry)
        expires = timezone.now() + timedelta(seconds=ttl)
        hold = SeatHold.objects.create(
            request=req, user=user, run_id=run_id, from_seq=from_seq, to_seq=to_seq,
            expires_at=expires,
        )  # fmt: skip
        SeatHoldItem.objects.bulk_create([SeatHoldItem(hold=hold, seat_id=s) for s in chosen])
        strategy.apply_update(ctx, rows, SeatStatus.HELD, hold_id=hold.hold_id)
        BookingRequest.objects.filter(pk=req.pk).update(
            status=RequestStatus.DONE, finished_at=timezone.now()
        )

        # passengers for Module 8 (Redis, same TTL)
        payload = [{**p, "seat_id": mapping[i]} for i, p in enumerate(passengers)]
        try:
            get_redis_connection("default").set(
                pax_key(hold.hold_id), json.dumps(payload, default=str), ex=ttl
            )
            cleanup["pax_key"] = pax_key(hold.hold_id)
        except RedisError as exc:
            raise ServiceUnavailable("Could not store the hold's passengers.") from exc

        # f. after commit: cache, realtime, metrics
        coach_of = dict(Seat.objects.filter(pk__in=chosen).values_list("seat_id", "run_coach_id"))
        transaction.on_commit(lambda: invalidate(run_id, class_code))
        held_events = [
            publish.SeatEvent(run_id, coach_of[sid], sid, from_seq, to_seq, "HELD", expires)
            for sid in chosen
        ]
        transaction.on_commit(lambda: publish.seat_batch(held_events))
        transaction.on_commit(
            lambda: logger.info(
                "hold.created",
                extra={"hold_id": hold.hold_id, "run_id": run_id, "seats": len(chosen)},
            )
        )
        return hold, chosen, mapping

    try:
        hold, chosen, mapping = run_txn("HOLD", work)
    except BaseException as exc:
        metrics.HOLD_TOTAL.labels(_hold_result(exc)).inc()
        metrics.HOLD_LATENCY.labels(used["strategy"]).observe(perf_counter() - started)
        # g. rolled back: free the Redis keys we set
        _release_keys(acquired, token)
        if cleanup["pax_key"]:
            _release_keys([cleanup["pax_key"]])
        raise

    metrics.HOLD_TOTAL.labels("created").inc()
    metrics.HOLD_LATENCY.labels(used["strategy"]).observe(perf_counter() - started)
    return HoldResult(
        hold=hold,
        created=True,
        seats=_seat_details(chosen),
        fare_quote=fare,
        passengers=[{**p, "seat_id": mapping[i]} for i, p in enumerate(passengers)],
    )


# --- read / release -------------------------
def _owned_hold(hold_id: int, user: User, *, lock: bool = False) -> SeatHold:
    qs = SeatHold.objects.select_for_update() if lock else SeatHold.objects
    hold = qs.filter(pk=hold_id).first()
    if hold is None or hold.user_id != user.pk:
        raise NotFound(f"Hold {hold_id} not found.")
    return hold


def get_hold(hold_id: int, user: User) -> dict[str, Any]:
    """Status of an owned hold with ``seconds_left``, its seats, passengers and fare quote."""
    hold = _owned_hold(hold_id, user)
    seat_ids = list(SeatHoldItem.objects.filter(hold=hold).values_list("seat_id", flat=True))
    left = max(0, int((hold.expires_at - timezone.now()).total_seconds()))
    req = BookingRequest.objects.get(pk=hold.request_id)
    run = TrainRun.objects.select_related("train").get(pk=hold.run_id)
    route = {
        r.stop_seq: r
        for r in TrainRoute.objects.filter(
            train_id=run.train_id, stop_seq__in=[hold.from_seq, hold.to_seq]
        )
    }
    distance = route[hold.to_seq].distance_km - route[hold.from_seq].distance_km
    return {
        "hold_id": hold.hold_id,
        "status": hold.status,
        "expires_at": hold.expires_at,
        "seconds_left": left if hold.status == HoldStatus.ACTIVE else 0,
        "seats": _seat_details(seat_ids),
        "run_id": hold.run_id,
        "train_no": run.train_id,
        "train_name": run.train.train_name,
        "journey_date": run.journey_date,
        "from_station": route[hold.from_seq].station_id,
        "to_station": route[hold.to_seq].station_id,
        "class_code": req.travel_class_id,
        "quota_code": req.quota_id,
        "passengers": _load_pax(hold.hold_id),
        "fare_quote": _fare_quote(run, req.travel_class_id, req.quota_id, distance, req.pax_count),
    }


def update_hold_passengers(
    hold_id: int, user: User, passengers: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Replace the passenger details of an ACTIVE hold (same head count, same berths).

    The berths chosen at hold time stay with the same positions; the key keeps its remaining TTL.

    Raises:
        NotFound: not your hold. Conflict: the hold is no longer active.
        ValidationFailed: the number of passengers changed.
    """
    hold = _owned_hold(hold_id, user)
    if hold.status != HoldStatus.ACTIVE or hold.expires_at <= timezone.now():
        raise HoldExpired()
    current = _load_pax(hold_id)
    if len(passengers) != len(current):
        raise ValidationFailed(
            f"This hold is for {len(current)} passenger(s).", code="BAD_PAX_COUNT"
        )
    payload = [{**p, "seat_id": current[i].get("seat_id")} for i, p in enumerate(passengers)]
    remaining = max(1, int((hold.expires_at - timezone.now()).total_seconds()))
    try:
        get_redis_connection("default").set(
            pax_key(hold_id), json.dumps(payload, default=str), ex=remaining
        )
    except RedisError as exc:
        raise ServiceUnavailable("Could not store the passengers.") from exc
    return payload


def release_hold(hold_id: int, user: User) -> None:
    """Release an ACTIVE hold early: rows still HELD by it become AVAILABLE again.

    Raises:
        NotFound: not the owner / unknown hold.
        HoldExpired: the hold already expired.
        Conflict: already converted to a booking.
    Releasing an already RELEASED hold is a no-op.
    """
    freed: dict[str, Any] = {}

    def work(ctx: TxnContext) -> None:
        hold = _owned_hold(hold_id, user, lock=True)
        if hold.status == HoldStatus.RELEASED:
            return
        if hold.status == HoldStatus.EXPIRED:
            raise HoldExpired()
        if hold.status != HoldStatus.ACTIVE:
            raise Conflict(f"Hold is {hold.status}.", code="HOLD_NOT_ACTIVE")
        seat_ids = list(SeatHoldItem.objects.filter(hold=hold).values_list("seat_id", flat=True))
        strategy = STRATEGIES[ctx.strategy]
        rows = strategy.lock_segments(ctx, hold.run_id, seat_ids, hold.from_seq, hold.to_seq)
        mine = [r for r in rows if r.status == SeatStatus.HELD and r.hold_id == hold.hold_id]
        strategy.apply_update(ctx, mine, SeatStatus.AVAILABLE, hold_id=None)
        hold.status = HoldStatus.RELEASED
        hold.closed_at = timezone.now()
        hold.save(update_fields=["status", "closed_at"])
        req = BookingRequest.objects.get(pk=hold.request_id)
        ctx.request_id = req.request_id
        class_code = req.travel_class_id
        coach_of = dict(Seat.objects.filter(pk__in=seat_ids).values_list("seat_id", "run_coach_id"))
        freed.update(
            run_id=hold.run_id, from_seq=hold.from_seq, to_seq=hold.to_seq, seat_ids=seat_ids,
        )  # fmt: skip
        transaction.on_commit(lambda: invalidate(hold.run_id, class_code))
        freed_events = [
            publish.SeatEvent(
                hold.run_id, coach_of[sid], sid, hold.from_seq, hold.to_seq, "AVAILABLE"
            )
            for sid in seat_ids
        ]
        transaction.on_commit(lambda: publish.seat_batch(freed_events))

    run_txn("ROLLBACK", work)
    if freed:
        keys = [
            seat_lock_key(freed["run_id"], s, freed["from_seq"], freed["to_seq"])
            for s in freed["seat_ids"]
        ]
        _release_keys([*keys, pax_key(hold_id)])


__all__ = ["HoldResult", "create_hold", "get_hold", "hold_total_fare", "release_hold"]


def hold_total_fare(hold: SeatHold) -> Any:
    """Fare of the whole group for ``hold`` (rupees, ``Decimal``) from the current fare rules."""
    req = BookingRequest.objects.get(pk=hold.request_id)
    run = TrainRun.objects.select_related("train").get(pk=hold.run_id)
    stops = _stops(run, hold.from_seq, hold.to_seq)
    distance = stops[hold.to_seq][0] - stops[hold.from_seq][0]
    return _fare_quote(run, req.travel_class_id, req.quota_id, distance, req.pax_count)["total"]
