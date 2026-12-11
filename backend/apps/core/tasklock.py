"""Single-instance guard for periodic tasks: a Redis lock ``beat:<name>`` (60 s by default).

If the previous run of a task is still going (or its lock has not expired) the new run
returns ``{"skipped": "locked"}`` instead of overlapping. If Redis is unreachable the task
runs anyway: every periodic task is idempotent and safe under concurrency.
"""

import functools
import logging
import uuid
from collections.abc import Callable
from typing import Any

from django_redis import get_redis_connection
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)
LOCK_TTL_SECONDS = 60


def lock_key(name: str) -> str:
    """Redis key of the lock for task ``name``."""
    return f"beat:{name}"


def single_instance(
    name: str, ttl: int = LOCK_TTL_SECONDS
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator: skip the call when another run of ``name`` holds the lock."""

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            token = uuid.uuid4().hex
            try:
                redis = get_redis_connection("default")
                got = redis.set(lock_key(name), token, nx=True, ex=ttl)
            except RedisError:
                logger.warning("task lock unavailable, running unguarded", extra={"task": name})
                return fn(*args, **kwargs)
            if not got:
                logger.info("task skipped: previous run still active", extra={"task": name})
                return {"skipped": "locked"}
            try:
                return fn(*args, **kwargs)
            finally:
                try:
                    if redis.get(lock_key(name)) in (token, token.encode()):
                        redis.delete(lock_key(name))
                except RedisError:
                    pass

        return wrapper

    return decorate
