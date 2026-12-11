"""Payment gateways: Razorpay (test or live keys) and a deterministic fake for dev and load tests.

Money crosses this boundary in **paise** (integers); the rest of the system uses rupees.
"""

import hashlib
import hmac
import itertools
import os
import random
import threading
import time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

from django.conf import settings
from django_redis import get_redis_connection
from redis.exceptions import RedisError

FAKE_KEY_SECRET = "fake-key-secret"
FAKE_WEBHOOK_SECRET = "fake-webhook-secret"


class GatewayError(Exception):
    """The gateway rejected or failed a request (retryable for refunds)."""


def to_paise(amount: Decimal) -> int:
    """Rupees (``Decimal``) -> paise (``int``), rounded half up."""
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _hmac_hex(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


class PaymentGateway(Protocol):
    """What the payment services need from a gateway."""

    key_id: str

    def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> str:
        """Create an order and return its id."""

    def verify_signature(self, order_id: str, payment_id: str, signature: str) -> bool:
        """Check the checkout signature ``HMAC_SHA256(order_id|payment_id)``."""

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        """Check the ``X-Razorpay-Signature`` header of a webhook body."""

    def refund(self, payment_id: str, amount_paise: int) -> str:
        """Refund (part of) a captured payment; return the refund reference."""


class RazorpayGateway:
    """Razorpay via the official SDK (test keys during development)."""

    def __init__(self, key_id: str, key_secret: str, webhook_secret: str) -> None:
        """Create the SDK client."""
        import razorpay

        self.key_id = key_id
        self._secret = key_secret
        self._webhook_secret = webhook_secret
        self._client: Any = razorpay.Client(auth=(key_id, key_secret))

    def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> str:
        """Create a Razorpay order (INR, payment auto-captured)."""
        try:
            order = self._client.order.create(
                {"amount": amount_paise, "currency": "INR", "receipt": receipt,
                 "notes": notes, "payment_capture": 1}  # fmt: skip
            )
        except Exception as exc:  # noqa: BLE001 - SDK raises several unrelated types
            raise GatewayError(f"order creation failed: {exc}") from exc
        return str(order["id"])

    def verify_signature(self, order_id: str, payment_id: str, signature: str) -> bool:
        """Constant-time comparison of the checkout signature."""
        expected = _hmac_hex(self._secret, f"{order_id}|{payment_id}".encode())
        return hmac.compare_digest(expected, signature or "")

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        """Constant-time comparison of the webhook signature."""
        if not self._webhook_secret:
            return False
        return hmac.compare_digest(_hmac_hex(self._webhook_secret, body), signature or "")

    def refund(self, payment_id: str, amount_paise: int) -> str:
        """Refund through the SDK."""
        try:
            return str(self._client.payment.refund(payment_id, {"amount": amount_paise})["id"])
        except Exception as exc:  # noqa: BLE001
            raise GatewayError(f"refund failed: {exc}") from exc


class FakeGateway:
    """In-process gateway: ids are deterministic, signatures use fixed secrets.

    ``FAKE_PAYMENT_FAIL_PCT`` and ``FAKE_PAYMENT_DELAY_MS`` shape :meth:`simulate_outcome`
    (used by ``POST /payments/fake/complete`` and by Locust).
    """

    key_id = "rzp_test_fake"
    # Unique per process start, so a restarted server (or a flushed Redis counter) can never
    # hand out an order id that an earlier run already stored in the payments table.
    _boot = f"{os.getpid():x}{int(time.time()):x}"
    _local_counter = itertools.count(1)
    _lock = threading.Lock()

    def __init__(self) -> None:
        """Use the real secrets when configured, otherwise fixed fake ones."""
        self._secret = settings.RAZORPAY_KEY_SECRET or FAKE_KEY_SECRET
        self._webhook_secret = settings.RAZORPAY_WEBHOOK_SECRET or FAKE_WEBHOOK_SECRET

    def _next_number(self) -> int:
        try:
            return int(get_redis_connection("default").incr("fake:order_seq"))
        except RedisError:
            with self._lock:
                return next(self._local_counter)

    def create_order(self, amount_paise: int, receipt: str, notes: dict[str, str]) -> str:
        """Return ``fake_order_<boot>_<n>``."""
        return f"fake_order_{self._boot}_{self._next_number()}"

    def sign(self, order_id: str, payment_id: str) -> str:
        """Checkout signature the fake 'client' sends (handy in tests)."""
        return _hmac_hex(self._secret, f"{order_id}|{payment_id}".encode())

    def verify_signature(self, order_id: str, payment_id: str, signature: str) -> bool:
        """Constant-time comparison of the checkout signature."""
        return hmac.compare_digest(self.sign(order_id, payment_id), signature or "")

    def sign_webhook(self, body: bytes) -> str:
        """Webhook signature (handy in tests)."""
        return _hmac_hex(self._webhook_secret, body)

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        """Constant-time comparison of the webhook signature."""
        return hmac.compare_digest(self.sign_webhook(body), signature or "")

    def refund(self, payment_id: str, amount_paise: int) -> str:
        """Always succeeds: ``fake_rfnd_<payment id>_<amount>``."""
        return f"fake_rfnd_{payment_id}_{amount_paise}"

    def simulate_outcome(self) -> tuple[str, int]:
        """``("success"|"fail", delay_ms)`` according to the configured failure rate / delay."""
        delay = int(settings.FAKE_PAYMENT_DELAY_MS)
        if delay > 0:
            time.sleep(delay / 1000)
        failed = random.uniform(0, 100) < float(settings.FAKE_PAYMENT_FAIL_PCT)
        return ("fail" if failed else "success"), delay


def get_gateway() -> PaymentGateway:
    """The gateway selected by ``PAYMENT_MODE`` (``razorpay`` or ``fake``)."""
    if settings.PAYMENT_MODE == "razorpay":
        return RazorpayGateway(
            settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET, settings.RAZORPAY_WEBHOOK_SECRET
        )
    return FakeGateway()
