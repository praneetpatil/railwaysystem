"""Test settings: fast hasher, eager Celery, in-memory channel layer.

Redis is still used for the cache (hold tests need it); set REDIS_URL if not local.
"""

from .base import *  # noqa: F403
from .base import REST_FRAMEWORK as _BASE_REST_FRAMEWORK

DEBUG = False
SECRET_KEY = "test-secret-key"
ALLOWED_HOSTS = ["*"]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
REST_FRAMEWORK = {**_BASE_REST_FRAMEWORK, "DEFAULT_THROTTLE_CLASSES": ()}
CC_LOG_CLOSE_AFTER_WRITE = True  # many test threads: keep PostgreSQL connections low

# Tests flush the cache (flushdb / cache.clear). Use Redis databases the running dev server
# never touches (it uses 0-2), so a test run cannot wipe live holds, seat locks or passengers.
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{REDIS_URL}/15",  # noqa: F405
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}
CELERY_BROKER_URL = f"{REDIS_URL}/14"  # noqa: F405
CELERY_RESULT_BACKEND = f"{REDIS_URL}/14"  # noqa: F405
