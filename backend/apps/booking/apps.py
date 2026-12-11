"""App configuration for booking."""

from django.apps import AppConfig


class BookingConfig(AppConfig):
    """Config for the booking app."""

    name = "apps.booking"
    label = "booking"
    default_auto_field = "django.db.models.BigAutoField"
