# ruff: noqa: E501
"""Table-driven tests of the pure refund rules (no database)."""

from decimal import Decimal

import pytest

from apps.waitlist.services.refund import FLAT_CHARGE, compute_refund

CLASSES = ["1A", "EC", "2A", "3A", "CC", "3E", "SL", "2S"]
FARE = Decimal("1000.00")


def cnf(class_code: str, hours: float, quota: str = "GN", fare: Decimal = FARE):  # type: ignore[no-untyped-def]
    return compute_refund(
        fare=fare, class_code=class_code, quota_code=quota, status_before="CNF",
        hours_before_departure=hours,
    )  # fmt: skip


def test_flat_charges_per_class() -> None:
    assert FLAT_CHARGE == {
        "1A": 240, "EC": 240, "2A": 200, "3A": 180, "CC": 180, "3E": 180, "SL": 120, "2S": 60,
    }  # fmt: skip


@pytest.mark.parametrize("class_code", CLASSES)
def test_over_48_hours_only_the_flat_charge(class_code: str) -> None:
    q = cnf(class_code, 72)
    assert q.cancellation_charge == FLAT_CHARGE[class_code] and q.rule == "OVER_48H"
    assert q.refund_amount == FARE - FLAT_CHARGE[class_code]


@pytest.mark.parametrize("class_code", CLASSES)
@pytest.mark.parametrize("hours", [48, 24, 12])
def test_12_to_48_hours_is_25_percent_with_flat_minimum(class_code: str, hours: float) -> None:
    q = cnf(class_code, hours)
    charge = max(Decimal("250.00"), FLAT_CHARGE[class_code])
    assert (q.cancellation_charge, q.refund_amount, q.rule) == (charge, FARE - charge, "H12_48")


@pytest.mark.parametrize("class_code", CLASSES)
@pytest.mark.parametrize("hours", [11.99, 8, 4])
def test_4_to_12_hours_is_50_percent_with_flat_minimum(class_code: str, hours: float) -> None:
    q = cnf(class_code, hours)
    charge = max(Decimal("500.00"), FLAT_CHARGE[class_code])
    assert (q.cancellation_charge, q.refund_amount, q.rule) == (charge, FARE - charge, "H4_12")


@pytest.mark.parametrize("class_code", CLASSES)
@pytest.mark.parametrize("hours", [3.99, 1, 0, -5])
def test_under_4_hours_or_after_departure_no_refund(class_code: str, hours: float) -> None:
    q = cnf(class_code, hours)
    assert q.refund_amount == 0 and q.cancellation_charge == FARE and q.rule == "LESS_THAN_4H"


def test_charge_never_exceeds_the_fare() -> None:
    q = cnf("SL", 72, fare=Decimal("100.00"))
    assert (q.cancellation_charge, q.refund_amount) == (Decimal("100.00"), Decimal("0.00"))
    q2 = cnf("1A", 30, fare=Decimal("50.00"))
    assert q2.refund_amount == 0


def test_flat_minimum_beats_percentage_for_cheap_tickets() -> None:
    q = cnf("SL", 30, fare=Decimal("300.00"))  # 25% = 75 < 120
    assert q.cancellation_charge == Decimal("120.00") and q.refund_amount == Decimal("180.00")
    q2 = cnf("SL", 8, fare=Decimal("300.00"))  # 50% = 150 > 120
    assert q2.cancellation_charge == Decimal("150.00")


def test_rounding_is_half_up() -> None:
    q = cnf("SL", 8, fare=Decimal("1000.01"))  # 50% = 500.005 -> 500.01
    assert q.cancellation_charge == Decimal("500.01") and q.refund_amount == Decimal("500.00")


@pytest.mark.parametrize("status", ["RAC", "WL"])
@pytest.mark.parametrize("quota", ["GN", "TQ"])
@pytest.mark.parametrize("hours", [100, 5, 0, -3])
def test_rac_and_wl_pay_a_flat_60_whatever_the_time_or_quota(
    status: str, quota: str, hours: float
) -> None:
    q = compute_refund(
        fare=Decimal("500.00"), class_code="SL", quota_code=quota, status_before=status,
        hours_before_departure=hours,
    )  # fmt: skip
    assert (q.cancellation_charge, q.refund_amount, q.rule) == (
        Decimal("60.00"),
        Decimal("440.00"),
        "QUEUE_CANCEL",
    )
    cheap = compute_refund(
        fare=Decimal("40.00"), class_code="SL", quota_code=quota, status_before=status,
        hours_before_departure=hours,
    )  # fmt: skip
    assert cheap.refund_amount == 0 and cheap.cancellation_charge == Decimal("40.00")


@pytest.mark.parametrize("quota", ["TQ", "PT"])
def test_confirmed_tatkal_is_not_refundable(quota: str) -> None:
    q = cnf("3A", 200, quota=quota)
    assert q.refund_amount == 0 and q.rule == "TATKAL_NO_REFUND"


def test_chart_dropped_gets_the_full_fare_back() -> None:
    q = compute_refund(
        fare=FARE, class_code="SL", quota_code="TQ", status_before="WL",
        hours_before_departure=0, chart_dropped=True,
    )  # fmt: skip
    assert (q.cancellation_charge, q.refund_amount, q.rule) == (
        Decimal("0.00"),
        FARE,
        "CHART_DROPPED",
    )


def test_unknown_class_is_rejected() -> None:
    with pytest.raises(ValueError):
        cnf("XX", 100)
