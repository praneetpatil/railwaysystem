"""Active locking strategy and isolation level (decision D9)."""

import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

from django.conf import settings
from django.utils import timezone
from django_redis import get_redis_connection
from redis.exceptions import RedisError

from apps.concurrency.models import AuditLog
from apps.core.enums import Isolation, LockStrategy
from apps.core.exceptions import ServiceUnavailable, ValidationFailed

logger = logging.getLogger(__name__)
CONFIG_REDIS_KEY = "cc:config"


@dataclass(frozen=True)
class CcConfig:
    """Active concurrency configuration."""

    strategy: str
    isolation: str


def get_active_config() -> CcConfig:
    """Strategy and isolation from Redis ``cc:config``, falling back to settings defaults."""
    strategy, isolation = settings.LOCK_STRATEGY, settings.ISOLATION
    try:
        raw = get_redis_connection("default").get(CONFIG_REDIS_KEY)
        if raw:
            data = json.loads(raw)
            strategy = data.get("strategy", strategy)
            isolation = data.get("isolation", isolation)
    except (RedisError, ValueError):
        logger.debug("cc:config unavailable, using settings defaults")
    return CcConfig(LockStrategy(strategy).value, Isolation(isolation).value)


def set_active_config(strategy: str, isolation: str, actor: Any = None) -> CcConfig:
    """Switch strategy / isolation at runtime and write an ``audit_log`` row.

    Raises:
        ValidationFailed: unknown strategy or isolation level.
        ServiceUnavailable: Redis (where the setting lives) is down.
    """
    if strategy not in LockStrategy.values:
        raise ValidationFailed(
            f"Unknown strategy {strategy}.",
            code="INVALID_CONFIG",
            details={"allowed": LockStrategy.values},
        )
    if isolation not in Isolation.values:
        raise ValidationFailed(
            f"Unknown isolation level {isolation}.",
            code="INVALID_CONFIG",
            details={"allowed": Isolation.values},
        )
    old, new = get_active_config(), CcConfig(strategy, isolation)
    payload = {
        **asdict(new),
        "updated_at": timezone.now().isoformat(),
        "by": getattr(actor, "pk", None),
    }
    try:
        get_redis_connection("default").set(CONFIG_REDIS_KEY, json.dumps(payload))
    except RedisError as exc:
        raise ServiceUnavailable("Could not store the configuration in Redis.") from exc
    AuditLog.objects.create(
        actor_user_id=getattr(actor, "pk", None),
        entity_type="RUN",
        entity_id=CONFIG_REDIS_KEY,
        action="CONFIG_CHANGE",
        old_value=asdict(old),
        new_value=asdict(new),
    )
    return new
