"""Fixtures for the cross-app test suites (factories, concurrency scenarios)."""

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connections
from django_redis import get_redis_connection

from apps.core.exceptions import DomainError
from tests.factories import make_open_run, purge_world

#: PostgreSQL allows 100 connections and every worker uses two (default + the autonomous "log"
#: connection), so the pool is capped well below that. Tasks beyond the pool size queue up.
MAX_WORKERS = 28


@pytest.fixture
def engine_world() -> Iterator[SimpleNamespace]:
    """Committed world for the concurrency tests (modules mark ``django_db(transaction=True)``): a 5-stop train, 2 SL coaches, an OPEN run,
    200 passengers. Everything is removed afterwards."""
    call_command("seed_demo", verbosity=0)
    world = make_open_run(coaches={"SL": 2}, stations=5, users=200)
    try:
        get_redis_connection("default").flushdb()
    except Exception:  # noqa: BLE001
        pass
    yield world
    purge_world()


class Outcome(SimpleNamespace):
    """Result of one attempt: ``kind`` is ``OK``, a domain error code, or ``UNEXPECTED``."""

    kind: str
    detail: Any = None


def run_attempts(
    count: int, attempt: Callable[[int], Any], workers: int = MAX_WORKERS
) -> list[Outcome]:
    """Run ``attempt(i)`` for ``i`` in ``range(count)`` on a thread pool.

    The first ``workers`` attempts are released together by a barrier, so they really contend;
    the rest follow as threads free up. A ``DomainError`` is a clean failure (its ``code`` is the
    outcome); anything else is recorded as ``UNEXPECTED`` with the exception.
    """
    workers = min(workers, count)
    barrier = threading.Barrier(workers)

    def wrap(i: int) -> Outcome:
        try:
            if i < workers:
                barrier.wait(timeout=60)
            attempt(i)
            return Outcome(kind="OK")
        except DomainError as exc:
            return Outcome(kind=exc.code, detail=exc)
        except Exception as exc:  # noqa: BLE001
            return Outcome(kind="UNEXPECTED", detail=repr(exc))
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(wrap, range(count)))
