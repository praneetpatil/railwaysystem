"""App configuration for waitlist."""

from django.apps import AppConfig


class WaitlistConfig(AppConfig):
    """Config for the waitlist app."""

    name = "apps.waitlist"
    label = "waitlist"
    default_auto_field = "django.db.models.BigAutoField"
