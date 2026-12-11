"""Base settings shared by every environment."""

from datetime import timedelta
from pathlib import Path
from typing import Protocol, cast

import environ
from kombu.entity import Exchange, Queue

BASE_DIR = Path(__file__).resolve().parent.parent.parent


# Kombu's constructors are untyped; describe the exact calls used in these settings.
class _ExchangeFactory(Protocol):
    def __call__(self, name: str, *, type: str) -> Exchange: ...


class _QueueFactory(Protocol):
    def __call__(self, name: str, exchange: Exchange, *, routing_key: str) -> Queue: ...


_make_exchange = cast(_ExchangeFactory, Exchange)
_make_queue = cast(_QueueFactory, Queue)

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY", default="insecure-dev-key-change-me")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])

APPS = [
    "core",
    "accounts",
    "catalog",
    "inventory",
    "booking",
    "waitlist",
    "payments",
    "realtime",
    "concurrency",
    "monitoring",
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "channels",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "django_filters",
    "corsheaders",
    "django_celery_beat",
    "django_prometheus",
    *[f"apps.{name}" for name in APPS],
]

MIDDLEWARE = [
    "django_prometheus.middleware.PrometheusBeforeMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_prometheus.middleware.PrometheusAfterMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Database: PostgreSQL schema "rail" (search_path rail,public) -------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", default="railway"),
        "USER": env("DB_USER", default="postgres"),
        "PASSWORD": env("DB_PASSWORD", default=""),
        "HOST": env("DB_HOST", default="localhost"),
        "PORT": env("DB_PORT", default="5432"),
        "OPTIONS": {"options": "-c search_path=rail,public"},
        # ASGI runs every request in a fresh thread, and a persistent connection (CONN_MAX_AGE > 0)
        # belongs to its thread, so under uvicorn they pile up until PostgreSQL answers "too many
        # clients". Default 0 (close at the end of each request); use 60 only under WSGI.
        "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=0),
        "CONN_HEALTH_CHECKS": True,
        "ATOMIC_REQUESTS": False,
    }
}
# Autonomous connection to the same database: transaction_log rows written here survive
# a rollback of the booking transaction (see apps.concurrency.services.run_txn).
DATABASES["log"] = {
    **DATABASES["default"],
    "ATOMIC_REQUESTS": False,
    "TEST": {"MIRROR": "default"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

# --- Redis: db0 cache, db1 Celery broker, db2 Channels --------------------------
# 127.0.0.1, not localhost: on Windows "localhost" tries ::1 first and the portable Redis listens on
# IPv4 only, so every new connection waited ~2 s for the fallback.
REDIS_URL = env("REDIS_URL", default="redis://127.0.0.1:6379").rstrip("/")

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"{REDIS_URL}/0",
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}

CELERY_BROKER_URL = f"{REDIS_URL}/1"
CELERY_RESULT_BACKEND = f"{REDIS_URL}/1"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_DEFAULT_QUEUE = "maintenance"
# Declared so that a worker started without -Q consumes all three queues (otherwise it only
# reads the default queue and hold expiry, promotion and tickets never run).
CELERY_TASK_QUEUES: tuple[Queue, ...] = tuple(
    _make_queue(q, _make_exchange(q, type="direct"), routing_key=q)
    for q in ("critical", "notifications", "maintenance")
)
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_SOFT_TIME_LIMIT = 90  # defaults; critical tasks set 20 / 30 s themselves
CELERY_TASK_TIME_LIMIT = 120
CELERY_TASK_ROUTES = {
    # critical: must run within seconds
    "booking.expire_holds": {"queue": "critical"},
    "waitlist.promote": {"queue": "critical"},
    "payments.retry_confirmations": {"queue": "critical"},
    # notifications
    "booking.send_ticket_email": {"queue": "notifications"},
    "booking.send_sms": {"queue": "notifications"},
    # maintenance
    "inventory.open_runs": {"queue": "maintenance"},
    "waitlist.prepare_charts": {"queue": "maintenance"},
    "waitlist.prepare_chart": {"queue": "maintenance"},
    "monitoring.run_invariant_checks": {"queue": "maintenance"},
    "payments.process_refunds": {"queue": "maintenance"},
    "payments.process_refund": {"queue": "maintenance"},
    "monitoring.snapshot_metrics": {"queue": "maintenance"},
    "monitoring.cleanup_logs": {"queue": "maintenance"},
    "monitoring.evaluate_alerts": {"queue": "maintenance"},
}
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        # channels-redis blocks on BZPOPMIN for 5 s, and redis-py 8 also defaults to a 5 s socket
        # timeout, so every quiet socket died with "Timeout reading from ..."; read for longer.
        "CONFIG": {"hosts": [{"address": f"{REDIS_URL}/2", "socket_timeout": 30}]},
    }
}

# --- DRF / JWT / OpenAPI ----------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": ("django_filters.rest_framework.DjangoFilterBackend",),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    # Overridable per scope (THROTTLE_ANON=100000/min ...) so a load test from one IP is not
    # rate limited; the defaults are the production limits.
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", default="60/min"),
        "user": env("THROTTLE_USER", default="300/min"),
        "login": env("THROTTLE_LOGIN", default="10/min"),
        "pnr": env("THROTTLE_PNR", default="30/min"),
        "register": env("THROTTLE_REGISTER", default="5/min"),
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Railway Seat Allocation & Reservation API",
    "DESCRIPTION": "Concurrent railway seat allocation and reservation system.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# --- Project settings ------------------------------------------------------------
HOLD_TTL_SECONDS = env.int("HOLD_TTL_SECONDS", default=600)
LOCK_STRATEGY = env("LOCK_STRATEGY", default="FINE_GRAINED")
ISOLATION = env("ISOLATION", default="READ_COMMITTED")
PAYMENT_MODE = env("PAYMENT_MODE", default="fake")  # "razorpay" | "fake"
RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET", default="")
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET", default="")
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:5173")
# Fake payment gateway (PAYMENT_MODE=fake): failure rate in percent and artificial delay
FAKE_PAYMENT_FAIL_PCT = env.float("FAKE_PAYMENT_FAIL_PCT", default=0.0)
FAKE_PAYMENT_DELAY_MS = env.int("FAKE_PAYMENT_DELAY_MS", default=0)
MIN_PAYMENT_SECONDS_LEFT = env.int("MIN_PAYMENT_SECONDS_LEFT", default=30)

# E-mail / SMS (console in development; set EMAIL_URL-style backends in production)
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="RailSeat <no-reply@railseat.local>")
SMS_GATEWAY = env("SMS_GATEWAY", default="apps.booking.sms.ConsoleSmsGateway")

# Monitoring (Module 13): thresholds of the alert rules, /metrics IP allow list (empty = open)
INVARIANT_HOLD_GRACE_SECONDS = env.int("INVARIANT_HOLD_GRACE_SECONDS", default=45)
ALERT_LATENCY_P95_MS = env.int("ALERT_LATENCY_P95_MS", default=500)
ALERT_DEADLOCKS_PER_MINUTE = env.int("ALERT_DEADLOCKS_PER_MINUTE", default=5)
WL_BACKLOG_GROWTH = env.int("WL_BACKLOG_GROWTH", default=20)
METRICS_ALLOWED_IPS = env.list("METRICS_ALLOWED_IPS", default=[])

# WebSockets: clients ping every 25 s; silent sockets are closed after this many seconds
WS_IDLE_TIMEOUT_SECONDS = env.int("WS_IDLE_TIMEOUT_SECONDS", default=70)
WS_IDLE_CHECK_SECONDS = env.float("WS_IDLE_CHECK_SECONDS", default=5.0)

# Concurrency engine (Module 7)
CC_LOCK_TIMEOUT = env("CC_LOCK_TIMEOUT", default="5s")
CC_LOCK_EVENTS = env.bool("CC_LOCK_EVENTS", default=True)
#: Close the autonomous "log" connection after every write (keeps connection count low).
CC_LOG_CLOSE_AFTER_WRITE = env.bool("CC_LOG_CLOSE_AFTER_WRITE", default=False)

# --- i18n / static ---------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "apps.accounts.validators.LetterAndDigitValidator"},
]

# --- Structured JSON logging -----------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        }
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
}
