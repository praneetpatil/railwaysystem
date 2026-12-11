"""Train search between two stations on a date.

One SQL query joins ``train_routes`` twice (boarding stop before destination stop) with
``train_runs`` on ``journey_date = date - day_offset`` so a train that left its origin on
D-1 and reaches the boarding station on D is found. Availability and fares for the
requested page are then attached with three more queries at most.
"""

from dataclasses import dataclass
from datetime import date, time
from typing import Any

from django.db import connection

from apps.catalog.models import Station
from apps.catalog.services.availability import AvailKey, get_availability_many
from apps.catalog.services.fare import FareQuote, load_rules, quote_fare
from apps.core.exceptions import ValidationFailed
from apps.inventory.models import ClassAvailability

_SEARCH_SQL = """
SELECT t.train_no, t.train_name, t.train_type, run.run_id, run.journey_date,
       r1.stop_seq, r1.departure_time, r1.day_offset, r1.distance_km,
       r2.stop_seq, r2.arrival_time, r2.day_offset, r2.distance_km,
       COALESCE((SELECT array_agg(d.weekday ORDER BY d.weekday)
                 FROM train_running_days d WHERE d.train_no = t.train_no), '{}') AS days
FROM train_routes r1
JOIN train_routes r2 ON r2.train_no = r1.train_no AND r2.stop_seq > r1.stop_seq
                    AND r2.station_code = %s
JOIN trains t ON t.train_no = r1.train_no AND t.is_active
JOIN train_runs run ON run.train_no = t.train_no
                   AND run.journey_date = %s::date - r1.day_offset::int
WHERE r1.station_code = %s AND run.run_status = 'OPEN'
ORDER BY r1.day_offset, r1.departure_time, t.train_no
"""


@dataclass(frozen=True)
class SearchHit:
    """One matching run (before availability and fares are attached)."""

    train_no: str
    train_name: str
    train_type: str
    run_id: int
    journey_date: date
    from_code: str
    from_seq: int
    departure: time
    from_day_offset: int
    from_km: int
    to_code: str
    to_seq: int
    arrival: time
    to_day_offset: int
    to_km: int
    running_days: list[int]

    @property
    def duration_minutes(self) -> int:
        """Minutes from departure at the boarding stop to arrival at the destination."""
        dep = self.departure.hour * 60 + self.departure.minute
        arr = self.arrival.hour * 60 + self.arrival.minute
        return (self.to_day_offset - self.from_day_offset) * 1440 + arr - dep

    @property
    def distance_km(self) -> int:
        """Distance between the two stops."""
        return self.to_km - self.from_km


def search_trains(from_code: str, to_code: str, on_date: date) -> list[SearchHit]:
    """Find OPEN runs that call at ``from_code`` and later at ``to_code`` on ``on_date``.

    Raises:
        ValidationFailed: if both stations are the same.
    """
    if from_code == to_code:
        raise ValidationFailed("From and To stations must differ.", code="SAME_STATION")
    with connection.cursor() as cur:
        cur.execute(_SEARCH_SQL, [to_code, on_date, from_code])
        rows = cur.fetchall()
    return [
        SearchHit(
            train_no=r[0], train_name=r[1], train_type=r[2], run_id=r[3], journey_date=r[4],
            from_code=from_code, from_seq=r[5], departure=r[6], from_day_offset=r[7],
            from_km=r[8], to_code=to_code, to_seq=r[9], arrival=r[10], to_day_offset=r[11],
            to_km=r[12], running_days=list(r[13]),
        )
        for r in rows
    ]  # fmt: skip


def _fare_dict(q: FareQuote) -> dict[str, Any]:
    return {
        "base": q.base,
        "reservation_fee": q.reservation_fee,
        "superfast_charge": q.superfast_charge,
        "tatkal_charge": q.tatkal_charge,
        "gst": q.gst,
        "total": q.total,
    }


def attach_classes(
    hits: list[SearchHit], quota_code: str, class_code: str | None = None
) -> list[dict[str, Any]]:
    """Return API rows: each hit with per-class fare and availability.

    Queries: class list (1), availability misses (<=3), fare rules (1).
    """
    if not hits:
        return []
    run_ids = [h.run_id for h in hits]
    cap_qs = ClassAvailability.objects.filter(run_id__in=run_ids, quota_id=quota_code)
    if class_code:
        cap_qs = cap_qs.filter(travel_class_id=class_code)
    classes_by_run: dict[int, list[str]] = {}
    for run_id, cls in cap_qs.order_by("travel_class_id").values_list("run_id", "travel_class_id"):
        classes_by_run.setdefault(run_id, []).append(cls)

    keys = [
        AvailKey(h.run_id, cls, quota_code, h.from_seq, h.to_seq)
        for h in hits
        for cls in classes_by_run.get(h.run_id, [])
    ]
    avail = get_availability_many(keys)
    all_classes = {k.class_code for k in keys}
    rules = (
        load_rules({h.train_type for h in hits}, all_classes, [quota_code]) if all_classes else []
    )

    out: list[dict[str, Any]] = []
    for h in hits:
        classes: list[dict[str, Any]] = []
        for cls in classes_by_run.get(h.run_id, []):
            try:
                fare: dict[str, Any] | None = _fare_dict(
                    quote_fare(
                        train_type=h.train_type, class_code=cls, quota_code=quota_code,
                        distance_km=h.distance_km, on_date=h.journey_date, rules=rules,
                    )
                )  # fmt: skip
            except ValidationFailed:
                fare = None
            a = avail[AvailKey(h.run_id, cls, quota_code, h.from_seq, h.to_seq)]
            classes.append(
                {
                    "class_code": cls,
                    "fare": fare["total"] if fare else None,
                    "availability": {"status": a.status, "available": a.available,
                                     "rac": a.rac, "wl": a.wl},
                }  # fmt: skip
            )
        out.append(
            {
                "run_id": h.run_id,
                "train_no": h.train_no,
                "train_name": h.train_name,
                "train_type": h.train_type,
                "journey_date": h.journey_date,
                "from": {"code": h.from_code, "seq": h.from_seq,
                         "departure": h.departure, "day_offset": h.from_day_offset},
                "to": {"code": h.to_code, "seq": h.to_seq,
                       "arrival": h.arrival, "day_offset": h.to_day_offset},
                "duration_minutes": h.duration_minutes,
                "distance_km": h.distance_km,
                "running_days": h.running_days,
                "classes": classes,
            }
        )  # fmt: skip
    return out


def autocomplete_stations(q: str, limit: int = 10) -> list[Station]:
    """Stations whose code starts with ``q`` or whose name/city contains it (exact code first)."""
    from django.db.models import Case, IntegerField, Q, Value, When

    q = q.strip()
    if not q:
        return []
    return list(
        Station.objects.filter(
            Q(station_code__istartswith=q) | Q(station_name__icontains=q) | Q(city__icontains=q)
        )
        .annotate(
            rank=Case(
                When(station_code__iexact=q, then=Value(0)),
                When(station_code__istartswith=q, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        )
        .order_by("rank", "station_code")[:limit]
    )
