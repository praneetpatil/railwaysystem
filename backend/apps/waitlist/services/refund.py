"""Refund rules (pure functions, no database).

Cancellation charge per passenger:

* chart dropped (waitlisted passenger removed at charting)        -> no charge, full fare back
* RAC / WL passenger cancels                                      -> Rs 60 (at most the fare)
* confirmed passenger on a Tatkal quota (TQ / PT)                 -> no refund
* confirmed, fewer than 4 h before departure (or after it)        -> no refund
* confirmed, 4 h <= time left < 12 h   -> charge = max(50 % of fare, flat charge)
* confirmed, 12 h <= time left <= 48 h -> charge = max(25 % of fare, flat charge)
* confirmed, more than 48 h before     -> charge = flat charge

The flat charge depends on the class: 1A/EC 240, 2A 200, 3A/CC/3E 180, SL 120, 2S 60 (rupees).
``refund = fare - charge`` (never below zero); amounts are rounded to paise, ROUND_HALF_UP.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

FLAT_CHARGE: dict[str, Decimal] = {
    "1A": Decimal("240"),
    "EC": Decimal("240"),
    "2A": Decimal("200"),
    "3A": Decimal("180"),
    "CC": Decimal("180"),
    "3E": Decimal("180"),
    "SL": Decimal("120"),
    "2S": Decimal("60"),
}
QUEUE_CHARGE = Decimal("60")  # RAC / waitlist clerkage
TATKAL_QUOTAS = frozenset({"TQ", "PT"})
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class RefundQuote:
    """Result of :func:`compute_refund`."""

    cancellation_charge: Decimal
    refund_amount: Decimal
    rule: str  # short name of the rule that applied (for logs and the UI)


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def compute_refund(
    *,
    fare: Decimal,
    class_code: str,
    quota_code: str,
    status_before: str,
    hours_before_departure: float,
    chart_dropped: bool = False,
) -> RefundQuote:
    """Charge and refund for one cancelled passenger.

    Args:
        fare: fare paid for this passenger.
        class_code: travel class (selects the flat charge).
        quota_code: quota (Tatkal quotas are non-refundable when confirmed).
        status_before: ``CNF``, ``RAC`` or ``WL`` at the moment of cancellation.
        hours_before_departure: hours between now and departure from the boarding station
            (negative after departure).
        chart_dropped: True when a waitlisted passenger is dropped at charting.

    Raises:
        ValueError: unknown class for a confirmed passenger.
    """
    fare = _money(fare)

    def quote(charge: Decimal, rule: str) -> RefundQuote:
        charge = _money(min(max(charge, Decimal("0")), fare))
        return RefundQuote(charge, fare - charge, rule)

    if chart_dropped:
        return quote(Decimal("0"), "CHART_DROPPED")
    if status_before in ("RAC", "WL"):
        return quote(QUEUE_CHARGE, "QUEUE_CANCEL")
    if quota_code in TATKAL_QUOTAS:
        return quote(fare, "TATKAL_NO_REFUND")
    if hours_before_departure < 4:
        return quote(fare, "LESS_THAN_4H")
    try:
        flat = FLAT_CHARGE[class_code]
    except KeyError as exc:
        raise ValueError(f"No cancellation charge defined for class {class_code}") from exc
    if hours_before_departure > 48:
        return quote(flat, "OVER_48H")
    if hours_before_departure >= 12:
        return quote(max(fare * Decimal("0.25"), flat), "H12_48")
    return quote(max(fare * Decimal("0.50"), flat), "H4_12")
