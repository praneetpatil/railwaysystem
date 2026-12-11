"""Shared admin helpers."""

from typing import Any

from django.contrib import admin
from django.http import HttpRequest


class ReadOnlyAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Read-only admin for logs, views and composite-key tables.

    Composite-primary-key rows have no single change-page URL, so links are disabled.
    """

    list_display_links = None
    list_per_page = 50
    show_full_result_count = False

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Never allow inserts from the admin."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Never allow edits from the admin (list view stays visible)."""
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Never allow deletes from the admin."""
        return False

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Staff with ADMIN role may view (User.has_perm grants ADMIN everything)."""
        return bool(request.user.has_perm("view"))
