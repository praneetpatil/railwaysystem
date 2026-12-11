"""Switchable locking strategies for ``seat_segment_inventory``.

Booking services never lock rows themselves: they call ``STRATEGIES[ctx.strategy]``:

* ``lock_segments`` reads (and, depending on the strategy, locks) the rows of the given seats
  over ``[from_seq, to_seq)``;
* ``apply_update`` changes their status, bumping ``version``.

``apply_update`` is guarded for every strategy (``status`` and, for OPTIMISTIC, ``version``
must still match what was read), so a stale read can never overwrite someone else's change:
a mismatch raises ``VersionConflict`` and the transaction is retried by ``run_txn``.
"""

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.db import connection

from apps.concurrency.errors import VersionConflict
from apps.concurrency.locklog import seat_key
from apps.core.enums import LockStrategy

if TYPE_CHECKING:
    from apps.concurrency.txn import TxnContext


@dataclass
class SegmentRow:
    """One ``seat_segment_inventory`` row as read by a strategy."""

    seat_id: int
    segment_no: int
    run_id: int
    class_code: str
    quota_code: str
    status: str
    version: int
    hold_id: int | None
    passenger_id: int | None


_COLUMNS = (
    "seat_id, segment_no, run_id, class_code, quota_code, status, version, hold_id, passenger_id"
)


def _rows(cursor: Any) -> list[SegmentRow]:
    return [SegmentRow(*r) for r in cursor.fetchall()]


def _keys(seat_ids: list[int], from_seq: int, to_seq: int) -> list[str]:
    return [seat_key(s, g) for s in sorted(seat_ids) for g in range(from_seq, to_seq)]


class LockStrategyBase:
    """Common behaviour; subclasses decide how rows are locked."""

    name: str = ""
    #: Use ``version`` as an extra guard in ``apply_update``.
    use_version = False

    # -- reading / locking ---------------------------------------------------------------------
    def lock_segments(
        self,
        ctx: "TxnContext",
        run_id: int,
        seat_ids: list[int],
        from_seq: int,
        to_seq: int,
        *,
        skip_locked: bool = False,
    ) -> list[SegmentRow]:
        """Read the rows (locking them as the strategy requires), ordered (seat, segment)."""
        raise NotImplementedError

    def _select(
        self, run_id: int, seat_ids: list[int], from_seq: int, to_seq: int, suffix: str = ""
    ) -> list[SegmentRow]:
        with connection.cursor() as cur:
            cur.execute(
                f"SELECT {_COLUMNS} FROM seat_segment_inventory "
                "WHERE run_id = %s AND seat_id = ANY(%s) AND segment_no >= %s AND segment_no < %s "
                f"ORDER BY seat_id, segment_no {suffix}",
                [run_id, sorted(seat_ids), from_seq, to_seq],
            )
            return _rows(cur)

    # -- writing ----------------
    def apply_update(
        self,
        ctx: "TxnContext",
        rows: list[SegmentRow],
        new_status: str,
        hold_id: int | None = None,
        passenger_id: int | None = None,
    ) -> None:
        """Set ``new_status`` (and hold/passenger) on ``rows``; bump ``version``.

        Raises:
            VersionConflict: some row no longer has the status (or version) that was read.
        """
        if not rows:
            return
        values = ", ".join(["(%s::bigint, %s::int, %s::int, %s::seat_status_t)"] * len(rows))
        params: list[Any] = [new_status, hold_id, passenger_id]
        for r in rows:
            params += [r.seat_id, r.segment_no, r.version, r.status]
        guard = " AND i.version = v.ver" if self.use_version else ""
        with connection.cursor() as cur:
            cur.execute(
                "UPDATE seat_segment_inventory i "
                "SET status = %s::seat_status_t, hold_id = %s, passenger_id = %s, "
                "    version = i.version + 1 "
                f"FROM (VALUES {values}) AS v(seat_id, seg, ver, st) "
                "WHERE i.seat_id = v.seat_id AND i.segment_no = v.seg "
                f"  AND i.status = v.st{guard}",
                params,
            )
            changed = cur.rowcount
        if changed != len(rows):
            raise VersionConflict(
                f"{len(rows) - changed} of {len(rows)} seat-segments changed since they were read"
            )


class GlobalLock(LockStrategyBase):
    """One advisory lock per run: everything on a run is serialised, plain reads."""

    name = LockStrategy.GLOBAL.value

    def lock_segments(
        self,
        ctx: "TxnContext",
        run_id: int,
        seat_ids: list[int],
        from_seq: int,
        to_seq: int,
        *,
        skip_locked: bool = False,
    ) -> list[SegmentRow]:
        """Take ``pg_advisory_xact_lock('run:<id>')`` then read without row locks."""
        key = f"run:{run_id}"
        ctx.events.requested([key])
        started = time.perf_counter()
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [key])
        ctx.events.granted([key], int((time.perf_counter() - started) * 1000))
        return self._select(run_id, seat_ids, from_seq, to_seq)


class FineGrained(LockStrategyBase):
    """``SELECT ... FOR UPDATE`` on exactly the requested rows, in (seat, segment) order."""

    name = LockStrategy.FINE_GRAINED.value

    def lock_segments(
        self,
        ctx: "TxnContext",
        run_id: int,
        seat_ids: list[int],
        from_seq: int,
        to_seq: int,
        *,
        skip_locked: bool = False,
    ) -> list[SegmentRow]:
        """Lock only the requested seat-segments; ``skip_locked`` omits rows others hold."""
        keys = _keys(seat_ids, from_seq, to_seq)
        ctx.events.requested(keys)
        started = time.perf_counter()
        rows = self._select(
            run_id, seat_ids, from_seq, to_seq,
            "FOR UPDATE SKIP LOCKED" if skip_locked else "FOR UPDATE",
        )  # fmt: skip
        wait = int((time.perf_counter() - started) * 1000)
        got = [seat_key(r.seat_id, r.segment_no) for r in rows]
        ctx.events.granted(got, wait)
        ctx.events.forget(sorted(set(keys) - set(got)))
        return rows


class Pessimistic2PL(LockStrategyBase):
    """Strict two-phase locking over the whole class/quota range of the journey.

    Growing phase: every row of the seats' class and quota over ``[from, to)`` is locked in
    sorted order (like ``fn_hold_seats_pessimistic``); nothing is released before commit
    (shrinking phase = commit/rollback). The phase is recorded as a ``run:<id>`` lock event.
    """

    name = LockStrategy.PESSIMISTIC_2PL.value

    def lock_segments(
        self,
        ctx: "TxnContext",
        run_id: int,
        seat_ids: list[int],
        from_seq: int,
        to_seq: int,
        *,
        skip_locked: bool = False,
    ) -> list[SegmentRow]:
        """Lock the full class range, return the rows of the requested seats."""
        phase = f"run:{run_id}"
        wanted = _keys(seat_ids, from_seq, to_seq)
        ctx.events.requested([phase, *wanted])
        started = time.perf_counter()
        with connection.cursor() as cur:
            cur.execute(
                f"SELECT {_COLUMNS} FROM seat_segment_inventory "
                "WHERE run_id = %s AND segment_no >= %s AND segment_no < %s "
                "  AND (class_code, quota_code) IN ("
                "       SELECT class_code, quota_code FROM seat_segment_inventory "
                "       WHERE run_id = %s AND seat_id = ANY(%s)) "
                "ORDER BY seat_id, segment_no FOR UPDATE",
                [run_id, from_seq, to_seq, run_id, sorted(seat_ids)],
            )
            locked = _rows(cur)
        wait = int((time.perf_counter() - started) * 1000)
        wanted_set = set(seat_ids)
        rows = [r for r in locked if r.seat_id in wanted_set]
        ctx.events.granted([phase, *(seat_key(r.seat_id, r.segment_no) for r in rows)], wait)
        return rows


class Optimistic(LockStrategyBase):
    """No locks: read versions, then UPDATE ... WHERE version = <read version>."""

    name = LockStrategy.OPTIMISTIC.value
    use_version = True

    def lock_segments(
        self,
        ctx: "TxnContext",
        run_id: int,
        seat_ids: list[int],
        from_seq: int,
        to_seq: int,
        *,
        skip_locked: bool = False,
    ) -> list[SegmentRow]:
        """Plain SELECT (nothing is locked); versions are checked on write."""
        return self._select(run_id, seat_ids, from_seq, to_seq)


STRATEGIES: dict[str, LockStrategyBase] = {
    s.name: s for s in (GlobalLock(), FineGrained(), Pessimistic2PL(), Optimistic())
}
