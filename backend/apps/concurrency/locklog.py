"""Lock-event logging: collected in memory, written in one ``executemany`` per attempt.

Events go to ``rail.lock_events`` through the autonomous ``log`` connection so they survive
rollbacks. ``resource_key`` is ``seat:{seat_id}:seg:{segment_no}`` or ``run:{run_id}``.
"""

import threading
from datetime import datetime
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import connections
from django.utils import timezone

from apps.concurrency.logdb import log_db
from apps.monitoring import metrics

MAX_EVENTS_PER_ATTEMPT = 2000

_INSERT = (
    "INSERT INTO lock_events (txn_id, resource_key, event_type, wait_ms, thread_name, event_at) "
    "VALUES (%s, %s, %s::lock_event_t, %s, %s, %s)"
)


def seat_key(seat_id: int, segment_no: int) -> str:
    """Resource key of one seat-segment."""
    return f"seat:{seat_id}:seg:{segment_no}"


class LockEventCollector:
    """Per-attempt collector of REQUEST / GRANTED / RELEASED / TIMEOUT / ABORTED events."""

    def __init__(self, txn_id: UUID) -> None:
        """Create an empty collector for ``txn_id``."""
        self.txn_id = txn_id
        self.enabled: bool = getattr(settings, "CC_LOCK_EVENTS", True)
        self._thread = threading.current_thread().name[:40]
        self._requested: dict[str, datetime] = {}
        self._granted: dict[str, tuple[datetime, int]] = {}

    def requested(self, keys: list[str]) -> None:
        """Record lock requests."""
        if self.enabled:
            now = timezone.now()
            for k in keys:
                self._requested.setdefault(k, now)

    def granted(self, keys: list[str], wait_ms: int) -> None:
        """Record that ``keys`` were locked after waiting ``wait_ms``."""
        metrics.LOCK_WAIT.observe(max(wait_ms, 0) / 1000)
        if self.enabled:
            now = timezone.now()
            for k in keys:
                self._requested.setdefault(k, now)
                self._granted[k] = (now, wait_ms)

    def forget(self, keys: list[str]) -> None:
        """Drop requests that were skipped (SKIP LOCKED) rather than granted."""
        for k in keys:
            self._requested.pop(k, None)

    def flush(self, outcome: str) -> None:
        """Write all events with one ``executemany``.

        ``outcome`` is ``commit``, ``timeout`` (lock_timeout hit) or ``abort``. Granted locks
        end with RELEASED in every case; ungranted requests end with TIMEOUT or ABORTED.
        """
        if not self.enabled or not self._requested:
            return
        rows: list[tuple[Any, ...]] = []
        end = timezone.now()
        for key, at in self._requested.items():
            rows.append((self.txn_id, key, "REQUEST", None, self._thread, at))
            if key in self._granted:
                g_at, wait = self._granted[key]
                rows.append((self.txn_id, key, "GRANTED", wait, self._thread, g_at))
                rows.append((self.txn_id, key, "RELEASED", None, self._thread, end))
            else:
                kind = "TIMEOUT" if outcome == "timeout" else "ABORTED"
                rows.append((self.txn_id, key, kind, None, self._thread, end))
            if len(rows) >= MAX_EVENTS_PER_ATTEMPT:
                break
        self._requested.clear()
        self._granted.clear()
        with log_db() as alias, connections[alias].cursor() as cur:
            cur.executemany(_INSERT, rows)
