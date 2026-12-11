"""App configuration for concurrency."""

from django.apps import AppConfig


class ConcurrencyConfig(AppConfig):
    """Config for the concurrency app."""

    name = "apps.concurrency"
    label = "concurrency"
    default_auto_field = "django.db.models.BigAutoField"
