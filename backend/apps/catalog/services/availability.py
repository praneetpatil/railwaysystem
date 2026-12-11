"""Segment-aware seat availability with a short-lived Redis cache.

A seat counts as available for a journey ``from_seq -> to_seq`` only if it is AVAILABLE on
EVERY segment in ``[from_seq, to_seq)``. Results are cached 30 s under
``avail:{run}:{class}:{quota}:{from}:{to}``; booking services call :func:`invalidate`
inside ``transaction.on_commit`` after every hold, booking, cancel, expiry and promotion.
"""

from collections.abc import Iterable
from dataclasses import asdict, dataclass

from django.core.cache import cache
from django.db import connection
from django.db.models import Count

from apps.inventory.models import ClassAvailability
from apps.waitlist.models import WaitlistQueue

CACHE_TTL_SECONDS = 30


@dataclass(frozen=True)
class AvailKey:
    """One availability question."""

    run_id: int
    class_code: str
    quota_code: str
    from_seq: int
    to_seq: int

    @property
    def cache_key(self) -> str:
        """Redis key for this question."""
        return (
            f"avail:{self.run_id}:{self.class_code}:{self.quota_code}"
            f":{self.from_seq}:{self.to_seq}"
        )


@dataclass(frozen=True)
class Availability:
    """Answer: status plus counts (``rac`` = free RAC slots, ``wl`` = people waiting)."""

    status: str  # AVAILABLE | RAC | WL | REGRET
    available: int
    rac: int
    wl: int

    def as_dict(self) -> dict[str, int | str]:
        """Plain dict for serializers and the cache."""
        return asdict(self)


_FREE_SEATS_SQL = """
WITH k(run_id, class_code, quota_code, f, t) AS (VALUES {values})
SELECT k.run_id, k.class_code, k.quota_code, k.f, k.t, COUNT(*)
FROM k
JOIN LATERAL (
    SELECT i.seat_id
    FROM seat_segment_inventory i
    WHERE i.run_id = k.run_id AND i.class_code = k.class_code AND i.quota_code = k.quota_code
      AND i.segment_no >= k.f AND i.segment_no < k.t
    GROUP BY i.seat_id
    HAVING bool_and(i.status = 'AVAILABLE') AND COUNT(*) = k.t - k.f
) s ON TRUE
GROUP BY k.run_id, k.class_code, k.quota_code, k.f, k.t
"""


def _decide(
    available: int, rac_capacity: int, rac_used: int, wl_limit: int, wl: int
) -> Availability:
    rac_free = max(rac_capacity - rac_used, 0)
    if available > 0:
        status = "AVAILABLE"
    elif rac_free > 0:
        status = "RAC"
    elif wl < wl_limit:
        status = "WL"
    else:
        status = "REGRET"
    return Availability(status=status, available=available, rac=rac_free, wl=wl)


def _compute(keys: list[AvailKey]) -> dict[AvailKey, Availability]:
    """Compute answers from the database: 3 queries for any number of keys."""
    free: dict[tuple[int, str, str, int, int], int] = {}
    values = ", ".join(["(%s::bigint, %s::varchar, %s::varchar, %s::int, %s::int)"] * len(keys))
    params = [v for k in keys for v in (k.run_id, k.class_code, k.quota_code, k.from_seq, k.to_seq)]
    with connection.cursor() as cur:
        cur.execute(_FREE_SEATS_SQL.format(values=values), params)
        for run_id, cls, quota, f, t, n in cur.fetchall():
            free[(run_id, cls, quota, f, t)] = n

    runs = {k.run_id for k in keys}
    classes = {k.class_code for k in keys}
    quotas = {k.quota_code for k in keys}
    capacity = {
        (c.run_id, c.travel_class_id, c.quota_id): c
        for c in ClassAvailability.objects.filter(
            run_id__in=runs, travel_class_id__in=classes, quota_id__in=quotas
        )
    }
    queue: dict[tuple[int, str, str, str], int] = {
        (r["run_id"], r["class_code"], r["quota_code"], r["queue_type"]): r["n"]
        for r in WaitlistQueue.objects.filter(
            run_id__in=runs, class_code__in=classes, quota_code__in=quotas
        )
        .values("run_id", "class_code", "quota_code", "queue_type")
        .annotate(n=Count("pk"))
    }

    result: dict[AvailKey, Availability] = {}
    for k in keys:
        cap = capacity.get((k.run_id, k.class_code, k.quota_code))
        qkey = (k.run_id, k.class_code, k.quota_code)
        result[k] = _decide(
            available=free.get((*qkey, k.from_seq, k.to_seq), 0),
            rac_capacity=cap.rac_capacity if cap else 0,
            rac_used=queue.get((*qkey, "RAC"), 0),
            wl_limit=cap.wl_limit if cap else 0,
            wl=queue.get((*qkey, "WL"), 0),
        )
    return result


def get_availability_many(keys: Iterable[AvailKey]) -> dict[AvailKey, Availability]:
    """Answer many questions: cache first, then one batched database pass for the misses."""
    unique = list(dict.fromkeys(keys))
    if not unique:
        return {}
    cached = cache.get_many([k.cache_key for k in unique])
    result: dict[AvailKey, Availability] = {}
    missing: list[AvailKey] = []
    for k in unique:
        hit = cached.get(k.cache_key)
        if hit is not None:
            result[k] = Availability(**hit)
        else:
            missing.append(k)
    if missing:
        fresh = _compute(missing)
        cache.set_many({k.cache_key: v.as_dict() for k, v in fresh.items()}, CACHE_TTL_SECONDS)
        result.update(fresh)
    return result


def get_availability(
    run_id: int, class_code: str, quota_code: str, from_seq: int, to_seq: int
) -> Availability:
    """Availability of one class/quota on a run for the journey ``from_seq -> to_seq``."""
    key = AvailKey(run_id, class_code, quota_code, from_seq, to_seq)
    return get_availability_many([key])[key]


def invalidate(run_id: int, class_code: str) -> None:
    """Drop every cached answer for a run and class (call inside ``transaction.on_commit``)."""
    cache.delete_pattern(f"avail:{run_id}:{class_code}:*")  # type: ignore[attr-defined]
