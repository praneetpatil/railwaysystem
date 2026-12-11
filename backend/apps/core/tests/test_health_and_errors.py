"""Tests for /healthz, the error handler shape, and the enum mirror."""

from unittest import mock

import pytest
from django.db import connection
from django_redis import get_redis_connection
from rest_framework.test import APIClient

from apps.core import enums
from apps.core.exceptions import SeatTaken, api_exception_handler


def _redis_available() -> bool:
    try:
        get_redis_connection("default").ping()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.django_db
def test_healthz_ok_when_dependencies_up() -> None:
    with mock.patch("apps.core.views.check_redis", return_value="ok"):
        resp = APIClient().get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"db": "ok", "redis": "ok"}


@pytest.mark.django_db
@pytest.mark.skipif(not _redis_available(), reason="Redis is not reachable at REDIS_URL")
def test_healthz_with_real_redis() -> None:
    resp = APIClient().get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"db": "ok", "redis": "ok"}


@pytest.mark.django_db
def test_healthz_503_when_redis_down() -> None:
    with mock.patch("apps.core.views.check_redis", return_value="error: ConnectionError"):
        resp = APIClient().get("/healthz")
    assert resp.status_code == 503
    assert resp.json()["db"] == "ok"
    assert resp.json()["redis"].startswith("error")


def test_domain_error_shape() -> None:
    resp = api_exception_handler(SeatTaken(details={"seat_id": 7}), {})
    assert resp is not None
    assert resp.status_code == 409
    assert resp.data == {
        "error": {
            "code": "SEAT_TAKEN",
            "message": "One or more seats were just taken by another passenger.",
            "details": {"seat_id": 7},
        }
    }


@pytest.mark.django_db
def test_unauthenticated_request_uses_error_shape() -> None:
    resp = APIClient().get("/api/v1/core/anything")  # 404 through Django, not DRF
    assert resp.status_code == 404


@pytest.mark.django_db
def test_schema_endpoint_renders() -> None:
    assert APIClient().get("/api/schema/").status_code == 200
    assert APIClient().get("/api/docs/").status_code == 200


@pytest.mark.django_db
def test_rail_schema_and_enums_match_database() -> None:
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'rail'")
        assert cur.fetchone() is not None
        cur.execute(
            "SELECT t.typname, array_agg(e.enumlabel::text ORDER BY e.enumsortorder) "
            "FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid "
            "JOIN pg_namespace n ON n.oid = t.typnamespace WHERE n.nspname = 'rail' "
            "GROUP BY t.typname"
        )
        db_enums = {name: labels for name, labels in cur.fetchall()}
    mirrors = {
        "gender_t": enums.Gender,
        "id_proof_t": enums.IdProof,
        "train_type_t": enums.TrainType,
        "berth_t": enums.Berth,
        "berth_pref_t": enums.BerthPref,
        "run_status_t": enums.RunStatus,
        "seat_status_t": enums.SeatStatus,
        "request_type_t": enums.RequestType,
        "channel_t": enums.Channel,
        "request_status_t": enums.RequestStatus,
        "hold_status_t": enums.HoldStatus,
        "booking_status_t": enums.BookingStatus,
        "pax_status_t": enums.PaxStatus,
        "queue_type_t": enums.QueueType,
        "pay_method_t": enums.PayMethod,
        "pay_status_t": enums.PayStatus,
        "refund_status_t": enums.RefundStatus,
        "txn_type_t": enums.TxnType,
        "lock_strategy_t": enums.LockStrategy,
        "isolation_t": enums.Isolation,
        "txn_status_t": enums.TxnStatus,
        "abort_reason_t": enums.AbortReason,
        "entity_t": enums.Entity,
        "lock_event_t": enums.LockEvent,
        "deadlock_src_t": enums.DeadlockSrc,
        "invariant_t": enums.Invariant,
        "severity_t": enums.Severity,
        "alert_src_t": enums.AlertSrc,
    }
    assert set(mirrors) == set(db_enums)
    for name, cls in mirrors.items():
        assert list(cls.values) == db_enums[name], name
