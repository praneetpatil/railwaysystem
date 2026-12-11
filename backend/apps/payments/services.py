"""Payment business logic: orders, verification, capture / failure handling, refunds.

Flow
----
``create_order`` -> client pays -> ``verify_and_capture`` (checkout callback) and/or the signed
webhook -> ``handle_captured`` (idempotent) -> ``booking.confirm_booking``. If the hold has
expired by then the money is refunded (``late payment``); a failed payment releases the hold.
"""

import json
import logging
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_redis import get_redis_connection
from redis.exceptions import RedisError

from apps.accounts.models import User
from apps.booking.models import Booking, SeatHold
from apps.booking.services import confirm_booking, release_hold
from apps.booking.services.hold import hold_total_fare
from apps.concurrency.config import get_active_config
from apps.concurrency.logdb import log_db
from apps.concurrency.models import TransactionLog
from apps.core.enums import AbortReason, HoldStatus, PayStatus, TxnStatus
from apps.core.exceptions import Conflict, HoldExpired, NotFound, ValidationFailed
from apps.monitoring.models import Alert
from apps.payments.gateway import GatewayError, PaymentGateway, get_gateway, to_paise
from apps.payments.models import Payment, Refund
from apps.realtime import publish

logger = logging.getLogger(__name__)
WEBHOOK_EVENT_TTL = 7 * 24 * 3600
LATE_PAYMENT_REASON = "HOLD_EXPIRED"


class RefundError(Exception):
    """A gateway refund failed (the task retries it)."""


# --- orders -------------------------
def create_order(user: User, hold_id: int, method: str) -> dict[str, Any]:
    """Create (or reuse) the gateway order for an ACTIVE hold.

    Raises:
        NotFound: unknown hold or not the owner.
        HoldExpired: the hold is not ACTIVE any more or has expired.
        Conflict: fewer than ``MIN_PAYMENT_SECONDS_LEFT`` seconds left (``HOLD_EXPIRING``).
    """
    gateway = get_gateway()
    with transaction.atomic():
        hold = SeatHold.objects.select_for_update().filter(pk=hold_id).first()
        if hold is None or hold.user_id != user.pk:
            raise NotFound(f"Hold {hold_id} not found.")
        left = (hold.expires_at - timezone.now()).total_seconds()
        if hold.status != HoldStatus.ACTIVE or left <= 0:
            raise HoldExpired(details={"hold_id": hold_id})
        if left < settings.MIN_PAYMENT_SECONDS_LEFT:
            raise Conflict(
                "The hold is about to expire; please start again.",
                code="HOLD_EXPIRING",
                details={"seconds_left": int(left)},
            )
        payment = (
            Payment.objects.select_for_update()
            .filter(hold_id=hold_id, status=PayStatus.INITIATED)
            .order_by("payment_id")
            .first()
        )
        if payment is None:
            total = Decimal(hold_total_fare(hold))
            order_id = gateway.create_order(
                to_paise(total), f"hold-{hold_id}", {"hold_id": str(hold_id), "user": str(user.pk)}
            )
            payment = Payment.objects.create(
                hold_id=hold_id, amount=total, method=method, status=PayStatus.INITIATED,
                gateway_order_id=order_id,
            )  # fmt: skip
    assert payment.gateway_order_id is not None
    return {
        "payment_id": payment.payment_id,
        "order_id": payment.gateway_order_id,
        "amount_paise": to_paise(payment.amount),
        "currency": "INR",
        "key_id": gateway.key_id,
        "prefill": {"name": user.full_name, "email": user.email, "contact": user.mobile},
    }


# --- capture / failure -------------------------
def _publish(user_id: int, event: str, payload: dict[str, Any]) -> None:
    try:
        publish.user_event(user_id, event, payload)
    except Exception:  # noqa: BLE001 - notifications must never break payment handling
        logger.exception("user_event failed")


def handle_captured(payment_id: int, gateway_payment_id: str) -> Booking | None:
    """The gateway captured the payment: mark it SUCCESS and confirm the booking.

    Idempotent: replays return the existing booking; a SUCCESS payment whose booking is
    still missing (earlier confirm failed) is confirmed again. If the hold has expired the
    money is refunded and ``None`` is returned.
    """
    with transaction.atomic():
        payment = Payment.objects.select_for_update().filter(pk=payment_id).first()
        if payment is None:
            raise NotFound(f"Payment {payment_id} not found.")
        if payment.status == PayStatus.REFUNDED:
            return None
        if payment.status != PayStatus.SUCCESS:
            payment.status = PayStatus.SUCCESS
            payment.gateway_txn_ref = gateway_payment_id
            payment.completed_at = timezone.now()
            payment.save(update_fields=["status", "gateway_txn_ref", "completed_at"])
    existing = Booking.objects.filter(hold_id=payment.hold_id).first()
    if existing is not None:
        return existing
    try:
        return confirm_booking(payment.hold_id, payment.payment_id)
    except HoldExpired:
        refund_late_payment(payment.payment_id)
        return None


def refund_late_payment(payment_id: int) -> Refund | None:
    """Refund the full amount of a payment that arrived after its hold expired.

    Creates a ``refunds`` row without cancellation (reason ``HOLD_EXPIRED``), asks the gateway
    to refund, and marks the payment REFUNDED on success. ``transaction_log`` already holds the
    ABORTED / HOLD_EXPIRED row written by the failed ``confirm_booking``. If the gateway call
    fails the refund stays PENDING and ``process_refund`` retries it.
    """
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment_id)
        if payment.status == PayStatus.REFUNDED:
            return Refund.objects.filter(payment=payment, reason=LATE_PAYMENT_REASON).first()
        refund = Refund.objects.filter(payment=payment, reason=LATE_PAYMENT_REASON).first()
        if refund is None:
            refund = Refund.objects.create(
                payment=payment, cancellation=None, cancellation_charge=0,
                refund_amount=payment.amount, status="PENDING", reason=LATE_PAYMENT_REASON,
            )  # fmt: skip
    hold = SeatHold.objects.get(pk=payment.hold_id)
    try:
        process_refund_now(refund.refund_id)
    except RefundError:
        from apps.payments.tasks import process_refund

        try:
            process_refund.delay(refund.refund_id)
        except Exception:  # noqa: BLE001 - eager mode re-raises Retry; a worker would just retry
            logger.warning("refund left PENDING for retry", extra={"refund_id": refund.refund_id})
    _publish(
        hold.user_id,
        "PAYMENT_REFUNDED",
        {"payment_id": payment.payment_id, "amount": str(payment.amount), "reason": "HOLD_EXPIRED"},
    )
    return Refund.objects.get(pk=refund.refund_id)


def _log_payment_failure(hold: SeatHold) -> None:
    """Record a ``transaction_log`` ABORTED row with abort_reason PAYMENT_FAILED."""
    cfg = get_active_config()
    now = timezone.now()
    with log_db() as alias:
        TransactionLog.objects.using(alias).create(
            txn_type="BOOK", lock_strategy=cfg.strategy, isolation_level=cfg.isolation,
            status=TxnStatus.ABORTED, abort_reason=AbortReason.PAYMENT_FAILED,
            request_id=hold.request_id, started_at=now, ended_at=now,
        )  # fmt: skip


def handle_failed(payment_id: int, reason: str | None = None) -> bool:
    """The payment failed: mark it FAILED and release the hold.

    Returns False (and changes nothing) if the payment already succeeded or was refunded.
    """
    with transaction.atomic():
        payment = Payment.objects.select_for_update().filter(pk=payment_id).first()
        if payment is None:
            raise NotFound(f"Payment {payment_id} not found.")
        if payment.status in (PayStatus.SUCCESS, PayStatus.REFUNDED):
            return False
        if payment.status != PayStatus.FAILED:
            payment.status = PayStatus.FAILED
            payment.completed_at = timezone.now()
            payment.save(update_fields=["status", "completed_at"])
    hold = SeatHold.objects.select_related("user").get(pk=payment.hold_id)
    try:
        release_hold(hold.hold_id, hold.user)
    except (HoldExpired, Conflict):
        logger.info("hold already closed", extra={"hold_id": hold.hold_id})
    _log_payment_failure(hold)
    _publish(
        hold.user_id,
        "PAYMENT_FAILED",
        {"payment_id": payment.payment_id, "hold_id": hold.hold_id, "reason": reason or ""},
    )
    return True


def verify_and_capture(
    user: User,
    payment_id: int,
    order_id: str,
    gateway_payment_id: str,
    signature: str,
) -> tuple[Payment, Booking | None]:
    """Checkout callback: verify the signature, then run :func:`handle_captured`.

    Raises:
        NotFound: unknown payment / not the owner.
        ValidationFailed: wrong order id or invalid signature (``INVALID_SIGNATURE``).
    """
    payment = Payment.objects.select_related("hold").filter(pk=payment_id).first()
    if payment is None or payment.hold.user_id != user.pk:
        raise NotFound(f"Payment {payment_id} not found.")
    if payment.gateway_order_id != order_id:
        raise ValidationFailed("Order does not belong to this payment.", code="ORDER_MISMATCH")
    if not get_gateway().verify_signature(order_id, gateway_payment_id, signature):
        raise ValidationFailed("Invalid payment signature.", code="INVALID_SIGNATURE")
    booking = handle_captured(payment_id, gateway_payment_id)
    payment.refresh_from_db()
    return payment, booking


# --- webhook -------------------------
def handle_webhook(body: bytes, signature: str, event_id: str | None) -> str:
    """Process a signed Razorpay webhook; return ``processed``, ``duplicate`` or ``ignored``.

    ValidationFailed: bad signature (INVALID_SIGNATURE) or unreadable body (BAD_PAYLOAD).
    ValidationFailed: bad signature or unreadable body (``INVALID_SIGNATURE`` / ``BAD_PAYLOAD``).
    """
    if not get_gateway().verify_webhook(body, signature):
        raise ValidationFailed("Invalid webhook signature.", code="INVALID_SIGNATURE")
    try:
        data = json.loads(body)
        event = str(data["event"])
        entity = data["payload"]["payment"]["entity"]
        gateway_payment_id, order_id = str(entity["id"]), str(entity["order_id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValidationFailed("Unreadable webhook payload.", code="BAD_PAYLOAD") from exc
    if event not in ("payment.captured", "payment.failed"):
        return "ignored"

    key = f"rzp:evt:{event_id or _digest(body)}"
    redis = None
    try:
        redis = get_redis_connection("default")
        if not redis.set(key, "1", nx=True, ex=WEBHOOK_EVENT_TTL):
            return "duplicate"
    except RedisError:
        redis = None  # database idempotency still protects us
    try:
        payment = Payment.objects.filter(gateway_order_id=order_id).first()
        if payment is None:
            return "ignored"
        if event == "payment.captured":
            handle_captured(payment.payment_id, gateway_payment_id)
        else:
            handle_failed(payment.payment_id, str(entity.get("error_description") or ""))
        return "processed"
    except BaseException:
        if redis is not None:  # let the gateway's retry through
            try:
                redis.delete(key)
            except RedisError:
                pass
        raise


def _digest(body: bytes) -> str:
    import hashlib

    return hashlib.sha256(body).hexdigest()


# --- refunds -------------------------
def process_refund_now(refund_id: int, gateway: PaymentGateway | None = None) -> str:
    """Send one PENDING refund to the gateway.

    Marks the refund PROCESSED (and the payment REFUNDED once its whole amount is refunded).

    Raises:
        RefundError: the gateway failed or the payment has no gateway reference.
    """
    gateway = gateway or get_gateway()
    with transaction.atomic():
        refund = Refund.objects.select_for_update().select_related("payment").get(pk=refund_id)
        if refund.status == "PROCESSED":
            return "PROCESSED"
        payment = refund.payment
        if not payment.gateway_txn_ref:
            raise RefundError("payment has no gateway reference")
        try:
            gateway.refund(payment.gateway_txn_ref, to_paise(refund.refund_amount))
        except GatewayError as exc:
            raise RefundError(str(exc)) from exc
        refund.status = "PROCESSED"
        refund.processed_at = timezone.now()
        refund.save(update_fields=["status", "processed_at"])
        refunded = sum(
            (r.refund_amount for r in Refund.objects.filter(payment=payment, status="PROCESSED")),
            Decimal("0"),
        )
        if refunded >= payment.amount and payment.status == PayStatus.SUCCESS:
            payment.status = PayStatus.REFUNDED
            payment.save(update_fields=["status"])
    return "PROCESSED"


def mark_refund_failed(refund_id: int, error: str) -> None:
    """Give up on a refund: status FAILED and an alert for the operations team."""
    Refund.objects.filter(pk=refund_id).update(status="FAILED")
    Alert.objects.create(
        severity="WARNING", source="SYSTEM",
        message=f"Refund {refund_id} failed after retries: {error}"[:255], ref_id=str(refund_id),
    )  # fmt: skip


__all__ = [
    "RefundError",
    "create_order",
    "handle_captured",
    "handle_failed",
    "handle_webhook",
    "mark_refund_failed",
    "process_refund_now",
    "refund_late_payment",
    "verify_and_capture",
]
