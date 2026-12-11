"""App configuration for inventory."""

from django.apps import AppConfig


class InventoryConfig(AppConfig):
    """Config for the inventory app."""

    name = "apps.inventory"
    label = "inventory"
    default_auto_field = "django.db.models.BigAutoField"
