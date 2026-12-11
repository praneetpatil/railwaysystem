"""Accounts admin."""

from django.contrib import admin

from apps.accounts.models import Role, User, UserSession
from apps.core.admin import ReadOnlyAdmin


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Roles."""

    list_display = ("role_id", "role_code", "description")
    search_fields = ("role_code",)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    """Users (password hash hidden)."""

    list_display = ("id", "email", "username", "full_name", "role", "is_active", "created_at")
    list_filter = ("role", "is_active", "gender")
    search_fields = ("email", "username", "full_name", "mobile")
    raw_id_fields = ("role",)
    readonly_fields = ("last_login", "created_at", "updated_at")
    exclude = ("password",)


@admin.register(UserSession)
class UserSessionAdmin(ReadOnlyAdmin):
    """Sessions (read-only)."""

    list_display = ("session_id", "user", "ip_address", "issued_at", "expires_at", "revoked")
    list_filter = ("revoked", "issued_at")
    search_fields = ("user__email",)
    raw_id_fields = ("user",)
