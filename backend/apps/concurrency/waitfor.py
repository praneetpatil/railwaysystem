"""Application-level wait-for graph with deadlock detection, kept in Redis.

Used with :class:`AppLock` (a Redis mutex) for application locks such as the promotion
worker's (Module 9). Data layout (prefix ``wfg``):

* ``wfg:edges``            hash  waiter txn -> JSON list of txns it waits for
* ``wfg:waiting``          hash  waiter txn -> resource it waits for
* ``wfg:holders:<res>``    set   txns holding ``res``
* ``wfg:held:<txn>``       set   resources held by ``txn``
* ``wfg:start``            hash  txn -> start timestamp (youngest = latest)
* ``wfg:victims``          hash  victim txn -> JSON {cycle, resources}

Every wait adds edges and runs a DFS cycle check. On a cycle the victim is the youngest
transaction in it: if that is the caller it raises ``DeadlockVictim`` at once, otherwise the
victim is flagged and raises on its next poll (``run_txn`` then logs the deadlock and retries).
"""

import json
import time
from typing import Any

from django_redis import get_redis_connection

from apps.concurrency.errors import DeadlockVictim, LockTimeout

PREFIX = "wfg"


def find_cycle(edges: dict[str, list[str]], start: str) -> list[str] | None:
    """Return a cycle (list of txns, beginning with ``start``) reachable back to ``start``."""
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    seen: set[str] = set()
    while stack:
        node, path = stack.pop()
        for nxt in edges.get(node, []):
            if nxt == start:
                return path
            if nxt not in seen:
                seen.add(nxt)
                stack.append((nxt, [*path, nxt]))
    return None


def _s(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


class WaitForGraph:
    """Wait-for graph over a Redis client (anything with the usual hash/set commands)."""

    def __init__(self, redis: Any, prefix: str = PREFIX) -> None:
        """Wrap ``redis``; ``prefix`` namespaces the keys."""
        self.r = redis
        self.p = prefix

    # -- bookkeeping -----------------------------------------------------------------------------
    def register(self, txn_id: str, started_at: float | None = None) -> None:
        """Remember when a transaction started (first call wins)."""
        self.r.hsetnx(
            f"{self.p}:start", txn_id, started_at if started_at is not None else time.time()
        )

    def acquire(self, txn_id: str, resource: str) -> None:
        """Record that ``txn_id`` holds ``resource``."""
        self.r.sadd(f"{self.p}:holders:{resource}", txn_id)
        self.r.sadd(f"{self.p}:held:{txn_id}", resource)

    def release_all(self, txn_id: str) -> list[str]:
        """Forget everything about ``txn_id``; return the resources it held."""
        held = [_s(x) for x in self.r.smembers(f"{self.p}:held:{txn_id}")]
        for res in held:
            self.r.srem(f"{self.p}:holders:{res}", txn_id)
        self.r.delete(f"{self.p}:held:{txn_id}")
        for h in ("edges", "waiting", "start", "victims"):
            self.r.hdel(f"{self.p}:{h}", txn_id)
        return held

    def end_wait(self, txn_id: str) -> None:
        """``txn_id`` is no longer waiting."""
        self.r.hdel(f"{self.p}:edges", txn_id)
        self.r.hdel(f"{self.p}:waiting", txn_id)

    # -- waiting -----------------------------------------------------------------------------------
    def _edges(self) -> dict[str, list[str]]:
        return {_s(k): json.loads(v) for k, v in self.r.hgetall(f"{self.p}:edges").items()}

    def begin_wait(self, txn_id: str, resource: str) -> None:
        """Add ``txn_id -> holders(resource)`` and look for a cycle.

        Raises:
            DeadlockVictim: if a cycle exists and ``txn_id`` is its youngest member.
        """
        holders = [_s(h) for h in self.r.smembers(f"{self.p}:holders:{resource}")]
        holders = [h for h in holders if h != txn_id]
        self.register(txn_id)
        self.r.hset(f"{self.p}:edges", txn_id, json.dumps(holders))
        self.r.hset(f"{self.p}:waiting", txn_id, resource)
        cycle = find_cycle(self._edges(), txn_id)
        if cycle is None:
            return
        starts = {_s(k): float(v) for k, v in self.r.hgetall(f"{self.p}:start").items()}
        victim = max(cycle, key=lambda t: (starts.get(t, 0.0), t))
        waiting = {_s(k): _s(v) for k, v in self.r.hgetall(f"{self.p}:waiting").items()}
        resources = [waiting.get(t, "") for t in cycle]
        if victim == txn_id:
            self.end_wait(txn_id)
            raise DeadlockVictim(cycle, resources)
        self.r.hset(
            f"{self.p}:victims", victim, json.dumps({"cycle": cycle, "resources": resources})
        )

    def check_victim(self, txn_id: str) -> None:
        """Raise ``DeadlockVictim`` if another transaction flagged ``txn_id`` as the victim."""
        raw = self.r.hget(f"{self.p}:victims", txn_id)
        if raw:
            self.r.hdel(f"{self.p}:victims", txn_id)
            self.end_wait(txn_id)
            info = json.loads(raw)
            raise DeadlockVictim(info["cycle"], info["resources"])


class AppLock:
    """Redis mutex per resource, integrated with the wait-for graph."""

    def __init__(self, graph: WaitForGraph, ttl: int = 30) -> None:
        """Create a lock manager using ``graph`` (and its Redis client)."""
        self.graph = graph
        self.ttl = ttl

    def _key(self, resource: str) -> str:
        return f"{self.graph.p}:lock:{resource}"

    def acquire(
        self, txn_id: str, resource: str, *, timeout: float = 5.0, poll: float = 0.01
    ) -> None:
        """Acquire ``resource`` for ``txn_id`` (re-entrant).

        Raises:
            DeadlockVictim: this txn must abort to break a deadlock.
            LockTimeout: not acquired within ``timeout`` seconds.
        """
        g, r = self.graph, self.graph.r
        g.register(txn_id)
        deadline = time.monotonic() + timeout
        while True:
            g.check_victim(txn_id)
            if r.set(self._key(resource), txn_id, nx=True, ex=self.ttl) or (
                _s(r.get(self._key(resource)) or b"") == txn_id
            ):
                g.acquire(txn_id, resource)
                g.end_wait(txn_id)
                return
            g.begin_wait(txn_id, resource)
            if time.monotonic() > deadline:
                g.end_wait(txn_id)
                raise LockTimeout(f"timed out waiting for {resource}")
            time.sleep(poll)

    def release_all(self, txn_id: str) -> None:
        """Release every lock held by ``txn_id`` and clear its graph state."""
        for res in self.graph.release_all(txn_id):
            if _s(self.graph.r.get(self._key(res)) or b"") == txn_id:
                self.graph.r.delete(self._key(res))


def default_app_lock() -> AppLock:
    """AppLock on the project's default Redis."""
    return AppLock(WaitForGraph(get_redis_connection("default")))
