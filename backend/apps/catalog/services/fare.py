"""Fare calculation (decision D13). The only place fares are computed.

Fare = base_per_km x max(distance, min_distance_km) + reservation_fee
       + superfast_charge (SUPERFAST/RAJDHANI/SHATABDI/DURONTO/VANDE_BHARAT, stored on the rule)
       + tatkal charge (quota TQ/PT: clamp(base x tatkal_pct/100, tatkal_min, tatkal_max)),
then GST (``gst_pct`` of that subtotal). Every component is rounded to 2 decimals
(ROUND_HALF_UP) and the total is the sum of the rounded components.

Children aged 5-11 pay the full adult fare in this project (``age`` is accepted by the
API but does not change the amount).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from apps.catalog.models import FareRule
from apps.core.exceptions import ValidationFailed

TATKAL_QUOTAS = frozenset({"TQ", "PT"})
#: Quotas without their own fare rule use another quota's rule.
QUOTA_FALLBACK = {"LD": "GN", "SS": "GN", "HP": "GN", "DF": "GN", "PT": "TQ"}
_CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class FareQuote:
    """Fare breakup in rupees."""

    distance_km: int
    base: Decimal
    reservation_fee: Decimal
    superfast_charge: Decimal
    tatkal_charge: Decimal
    gst: Decimal
    total: Decimal


def quota_chain(quota_code: str) -> list[str]:
    """Quota codes to try when looking for a rule, most specific first."""
    chain = [quota_code]
    while chain[-1] in QUOTA_FALLBACK:
        chain.append(QUOTA_FALLBACK[chain[-1]])
    return chain


def pick_rule(
    rules: Iterable[FareRule], train_type: str, class_code: str, quota_code: str, on_date: date
) -> FareRule | None:
    """Choose the rule valid on ``on_date`` for the type/class/quota (with quota fallback)."""
    candidates = [
        r
        for r in rules
        if r.train_type == train_type
        and r.travel_class_id == class_code
        and on_date in r.valid_during
    ]
    for quota in quota_chain(quota_code):
        for rule in candidates:
            if rule.quota_id == quota:
                return rule
    return None


def load_rules(
    train_types: Iterable[str], class_codes: Iterable[str], quota_codes: Iterable[str]
) -> list[FareRule]:
    """Fetch every candidate rule in one query (including fallback quotas)."""
    quotas = {q for code in quota_codes for q in quota_chain(code)}
    return list(
        FareRule.objects.filter(
            train_type__in=set(train_types),
            travel_class_id__in=set(class_codes),
            quota_id__in=quotas,
        )
    )


def quote_fare(
    *,
    train_type: str,
    class_code: str,
    quota_code: str,
    distance_km: int,
    on_date: date,
    rules: Sequence[FareRule] | None = None,
) -> FareQuote:
    """Compute the fare for one passenger.

    Args:
        train_type: ``train_type_t`` value of the train.
        class_code: travel class, e.g. ``SL``.
        quota_code: quota, e.g. ``GN`` or ``TQ``.
        distance_km: distance between boarding and destination.
        on_date: journey date (selects the rule by ``valid_during``).
        rules: preloaded rules to avoid a query (see :func:`load_rules`).

    Raises:
        ValidationFailed: if no fare rule applies.
    """
    pool = rules if rules is not None else load_rules([train_type], [class_code], [quota_code])
    rule = pick_rule(pool, train_type, class_code, quota_code, on_date)
    if rule is None:
        raise ValidationFailed(
            f"No fare rule for {train_type}/{class_code}/{quota_code} on {on_date}.",
            code="NO_FARE_RULE",
        )
    billable = max(distance_km, rule.min_distance_km)
    base = _money(rule.base_per_km * billable)
    tatkal = Decimal("0")
    if quota_code in TATKAL_QUOTAS and rule.tatkal_pct > 0:
        raw = base * rule.tatkal_pct / Decimal("100")
        tatkal = _money(min(max(raw, rule.tatkal_min), rule.tatkal_max))
    reservation = _money(rule.reservation_fee)
    superfast = _money(rule.superfast_charge)
    subtotal = base + reservation + superfast + tatkal
    gst = _money(subtotal * rule.gst_pct / Decimal("100"))
    return FareQuote(
        distance_km=distance_km,
        base=base,
        reservation_fee=reservation,
        superfast_charge=superfast,
        tatkal_charge=tatkal,
        gst=gst,
        total=subtotal + gst,
    )


def quote_fare_for_run(
    run_id: int, from_station: str, to_station: str, class_code: str, quota_code: str
) -> FareQuote:
    """Fare for one passenger on a run between two of its stations.

    Raises:
        NotFound: unknown run.
        ValidationFailed: stations not on the route / wrong order / no fare rule.
    """
    from apps.catalog.models import TrainRoute
    from apps.core.exceptions import NotFound
    from apps.inventory.models import TrainRun

    try:
        run = TrainRun.objects.select_related("train").get(pk=run_id)
    except TrainRun.DoesNotExist as exc:
        raise NotFound(f"Run {run_id} not found.") from exc
    from_seq, to_seq = run.segment_range(from_station, to_station)
    km = dict(
        TrainRoute.objects.filter(
            train_id=run.train_id, stop_seq__in=[from_seq, to_seq]
        ).values_list("stop_seq", "distance_km")
    )
    return quote_fare(
        train_type=run.train.train_type,
        class_code=class_code,
        quota_code=quota_code,
        distance_km=km[to_seq] - km[from_seq],
        on_date=run.journey_date,
    )
