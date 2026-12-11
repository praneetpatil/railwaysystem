"""App configuration for realtime."""

from django.apps import AppConfig


class RealtimeConfig(AppConfig):
    """Config for the realtime app."""

    name = "apps.realtime"
    label = "realtime"
    default_auto_field = "django.db.models.BigAutoField"
