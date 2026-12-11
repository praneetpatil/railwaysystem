"""Role-based DRF permissions."""

from typing import Any

from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


def _role(request: Request) -> str | None:
    user = request.user
    if not user or not user.is_authenticated:
        return None
    return str(user.role_code)


class IsPassenger(BasePermission):
    """PASSENGER role only."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Allow PASSENGER users."""
        return _role(request) == "PASSENGER"


class IsClerk(BasePermission):
    """CLERK role only."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Allow CLERK users."""
        return _role(request) == "CLERK"


class IsAdmin(BasePermission):
    """ADMIN role only."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Allow ADMIN users."""
        return _role(request) == "ADMIN"


class IsOps(BasePermission):
    """OPS or ADMIN."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Allow OPS and ADMIN users."""
        return _role(request) in {"OPS", "ADMIN"}


class IsOwnerOrStaff(BasePermission):
    """Object owner (``obj.user_id == request.user.pk``) or staff (OPS/ADMIN/CLERK)."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        """Any authenticated user may reach the view; objects are checked next."""
        return _role(request) is not None

    def has_object_permission(self, request: Request, view: APIView, obj: Any) -> bool:
        """Owner or staff."""
        role = _role(request)
        if role is None:
            return False
        return bool(getattr(obj, "user_id", None) == request.user.pk or role in STAFF_ROLES)


STAFF_ROLES = {"CLERK", "OPS", "ADMIN"}
