"""App configuration for catalog."""

from django.apps import AppConfig


class CatalogConfig(AppConfig):
    """Config for the catalog app."""

    name = "apps.catalog"
    label = "catalog"
    default_auto_field = "django.db.models.BigAutoField"
