"""Domain exceptions and the DRF exception handler.

Every error response has the shape::

    {"error": {"code": "SEAT_TAKEN", "message": "...", "details": {...}}}
"""

from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf_exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_default_handler


class DomainError(Exception):
    """Base class for business-rule errors that map to an HTTP response."""

    code: str = "DOMAIN_ERROR"
    http_status: int = 400
    default_message: str = "Request could not be processed."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Create the error; ``code`` overrides the class default."""
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        self.details: dict[str, Any] = details or {}
        super().__init__(self.message)


class SeatTaken(DomainError):
    """The requested seat segment is no longer available."""

    code = "SEAT_TAKEN"
    http_status = 409
    default_message = "One or more seats were just taken by another passenger."


class HoldExpired(DomainError):
    """The seat hold has expired."""

    code = "HOLD_EXPIRED"
    http_status = 410
    default_message = "Your seat hold has expired."


class NoSeatsAvailable(DomainError):
    """Not enough free berths; details carry RAC/WL availability."""

    code = "NO_SEATS"
    http_status = 409
    default_message = "Not enough seats are available for this journey."


class ServiceUnavailable(DomainError):
    """A required backing service (e.g. Redis) is unavailable."""

    code = "SERVICE_UNAVAILABLE"
    http_status = 503
    default_message = "A required service is temporarily unavailable."


class TooMuchContention(DomainError):
    """Retries were exhausted because of lock timeouts, deadlocks or version conflicts."""

    code = "BUSY"
    http_status = 503
    default_message = "The system is busy; please retry in a moment."


class NotFound(DomainError):
    """A requested resource does not exist."""

    code = "NOT_FOUND"
    http_status = 404
    default_message = "Resource not found."


class ValidationFailed(DomainError):
    """Input is well-formed but violates a business rule."""

    code = "VALIDATION_FAILED"
    http_status = 422
    default_message = "Validation failed."


class Conflict(DomainError):
    """The request conflicts with the current state."""

    code = "CONFLICT"
    http_status = 409
    default_message = "The request conflicts with the current state."


def error_response(
    code: str, message: str, status: int, details: dict[str, Any] | None = None
) -> Response:
    """Build a response in the standard error shape."""
    return Response(
        {"error": {"code": code, "message": message, "details": details or {}}},
        status=status,
    )


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    """DRF exception handler producing the project-wide error shape."""
    if isinstance(exc, DomainError):
        return error_response(exc.code, exc.message, exc.http_status, exc.details)
    if isinstance(exc, Http404):
        return error_response("NOT_FOUND", "Resource not found.", 404)
    if isinstance(exc, PermissionDenied):
        return error_response("PERMISSION_DENIED", "Permission denied.", 403)

    response = drf_default_handler(exc, context)
    if response is None:
        return None  # unhandled -> Django returns 500

    if isinstance(exc, drf_exceptions.ValidationError):
        raw: Any = exc.detail
        fields: Any = raw if isinstance(raw, dict) else {"non_field_errors": raw}
        return error_response(
            "VALIDATION_ERROR", "Invalid input.", response.status_code, {"fields": fields}
        )

    code = getattr(exc, "default_code", "error")
    message = str(exc.detail) if isinstance(exc, drf_exceptions.APIException) else str(exc)
    extra: dict[str, Any] = {}
    if "Retry-After" in response:
        extra["retry_after"] = response["Retry-After"]
    return error_response(str(code).upper(), message, response.status_code, extra)
