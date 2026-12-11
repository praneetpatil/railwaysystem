"""Real-time publishing used by the services (decision D10).

Services call these functions from ``transaction.on_commit`` so listeners never see
uncommitted state. They are synchronous (``async_to_sync`` over the channel layer) and never
raise: a broken channel layer must not break a booking.

Messages sent to browsers
-------------------------
* seat map group ``seatmap_<run_id>_<run_coach_id>``::

    {"type": "seat.update", "seat_id": 1, "from_seq": 1, "to_seq": 4, "status": "HELD",
     "hold_expires_at": "2026-12-01T10:15:00Z", "version": 1764583200123}

  All changes of one transaction for one coach are sent as one ``seat.batch``::

    {"type": "seat.batch", "updates": [<seat.update>, ...], "version": 1764583200123}

* user group ``user_<id>``::

    {"type": "user.event", "event": "BOOKING_CONFIRMED", "payload": {...}, "version": ...}

``version`` is a strictly increasing millisecond timestamp per process; clients ignore updates
older than the newest they have applied.
"""

import logging
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)

USER_EVENTS = frozenset(
    {
        "BOOKING_CONFIRMED",
        "HOLD_EXPIRED",
        "WAITLIST_PROMOTED",
        "PAYMENT_FAILED",
        "PAYMENT_REFUNDED",
        "BOOKING_CANCELLED",
    }
)

_version_lock = threading.Lock()
_last_version = 0


def next_version() -> int:
    """Strictly increasing millisecond timestamp (monotonic within this process)."""
    global _last_version
    with _version_lock:
        _last_version = max(_last_version + 1, int(time.time() * 1000))
        return _last_version


def seatmap_group(run_id: int, run_coach_id: int) -> str:
    """Channel-layer group of a coach's seat map."""
    return f"seatmap_{run_id}_{run_coach_id}"


def user_group(user_id: int) -> str:
    """Channel-layer group of one user."""
    return f"user_{user_id}"


@dataclass(frozen=True)
class SeatEvent:
    """A seat whose status changed for segments ``[from_seq, to_seq)``."""

    run_id: int
    run_coach_id: int
    seat_id: int
    from_seq: int
    to_seq: int
    status: str
    hold_expires_at: datetime | None = None

    def payload(self, version: int) -> dict[str, Any]:
        """The ``seat.update`` message body."""
        return {
            "type": "seat.update",
            "seat_id": self.seat_id,
            "from_seq": self.from_seq,
            "to_seq": self.to_seq,
            "status": self.status,
            "hold_expires_at": self.hold_expires_at.isoformat() if self.hold_expires_at else None,
            "version": version,
        }


def _group_send(group: str, message: dict[str, Any]) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    async_to_sync(layer.group_send)(group, message)


def seat_batch(events: Iterable[SeatEvent]) -> None:
    """Broadcast seat changes: one message per coach group (``seat.update`` or ``seat.batch``)."""
    by_group: dict[str, list[SeatEvent]] = {}
    for e in events:
        by_group.setdefault(seatmap_group(e.run_id, e.run_coach_id), []).append(e)
    for group, items in by_group.items():
        version = next_version()
        updates = [e.payload(version) for e in items]
        payload: dict[str, Any] = (
            updates[0]
            if len(updates) == 1
            else {"type": "seat.batch", "updates": updates, "version": version}
        )
        try:
            _group_send(group, {"type": payload["type"], "payload": payload})
        except Exception:  # noqa: BLE001 - never break the booking path
            logger.exception("seat broadcast failed", extra={"group": group})


def seat_changed(
    run_id: int,
    run_coach_id: int,
    seat_id: int,
    segments: tuple[int, int],
    status: str,
    hold_expires_at: datetime | None = None,
    by_user_id: int | None = None,
) -> None:
    """Broadcast one seat change (``by_user_id`` is accepted for compatibility and not sent)."""
    seat_batch(
        [
            SeatEvent(
                run_id, run_coach_id, seat_id, segments[0], segments[1], status, hold_expires_at
            )
        ]
    )


def user_event(user_id: int, event: str, payload: dict[str, Any] | None = None) -> None:
    """Send a personal event (one of :data:`USER_EVENTS`) to every socket of ``user_id``."""
    body = {
        "type": "user.event",
        "event": event,
        "payload": payload or {},
        "version": next_version(),
    }
    try:
        _group_send(user_group(user_id), {"type": "user.event", "payload": body})
    except Exception:  # noqa: BLE001
        logger.exception("user event failed", extra={"user_id": user_id, "event": event})
