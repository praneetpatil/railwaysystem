"""App configuration for core."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Config for the core app."""

    name = "apps.core"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        """Connect the structured Celery task logging."""
        from apps.core import celery_logging  # noqa: F401
