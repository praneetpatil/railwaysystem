"""App configuration for payments."""

from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    """Config for the payments app."""

    name = "apps.payments"
    label = "payments"
    default_auto_field = "django.db.models.BigAutoField"
