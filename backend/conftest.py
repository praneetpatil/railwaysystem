"""Shared pytest fixtures.

If no Redis server answers at REDIS_URL, tests transparently use an in-process fakeredis
behind django-redis (same API, including ``delete_pattern``), so cache tests still run.
"""

from collections.abc import Iterator
from typing import Any

import pytest


def _redis_up() -> bool:
    import redis
    from django.conf import settings

    try:
        redis.Redis.from_url(f"{settings.REDIS_URL}/15", socket_connect_timeout=0.3).ping()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture(autouse=True)
def redis_or_fake(settings: Any) -> Iterator[None]:
    """Swap the default cache for fakeredis when Redis is unreachable."""
    if not hasattr(redis_or_fake, "_up"):
        redis_or_fake._up = _redis_up()  # type: ignore[attr-defined]
    if not redis_or_fake._up:  # type: ignore[attr-defined]
        import fakeredis

        settings.CACHES = {
            "default": {
                "BACKEND": "django_redis.cache.RedisCache",
                "LOCATION": "redis://fake/0",
                "OPTIONS": {
                    "CLIENT_CLASS": "django_redis.client.DefaultClient",
                    "CONNECTION_POOL_KWARGS": {"connection_class": fakeredis.FakeConnection},
                },
            }
        }
    from django.core.cache import cache

    try:
        cache.clear()
    except Exception:  # noqa: BLE001
        pass
    yield


@pytest.fixture(autouse=True)
def reset_celery_thread_state() -> Iterator[None]:
    """An eager task that raised ``Retry`` can leave Celery's per-thread task state behind,
    which makes a later ``result.get()`` fail with "Never call result.get() within a task"."""
    yield
    from celery._state import _set_task_join_will_block, _task_stack

    _set_task_join_will_block(False)
    while _task_stack.pop() is not None:
        pass
