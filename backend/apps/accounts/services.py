"""Account business logic: registration, tokens, sessions, password change, ID masking."""

import re
import uuid
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.accounts.models import User, UserSession
from apps.core.exceptions import ValidationFailed

ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "AADHAAR": re.compile(r"^[0-9]{12}$"),
    "PAN": re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$"),
    "PASSPORT": re.compile(r"^[A-Z][0-9]{7}$"),
    "VOTER_ID": re.compile(r"^[A-Z0-9]{6,20}$"),
    "DL": re.compile(r"^[A-Z0-9]{6,20}$"),
}


def validate_id_proof(id_type: str, number: str) -> str:
    """Return the upper-cased ``number`` if it matches the format for ``id_type``.

    Raises:
        ValueError: if the format is wrong.
    """
    value = number.strip().upper().replace(" ", "")
    pattern = ID_PATTERNS.get(id_type)
    if pattern is None or not pattern.match(value):
        raise ValueError(f"Invalid {id_type} number format.")
    return value


def mask_id_proof(number: str) -> str:
    """Mask everything except the last 4 characters (``XXXXXXXX1234``)."""
    return "X" * max(len(number) - 4, 0) + number[-4:]


def register_user(
    *,
    email: str,
    password: str,
    full_name: str,
    mobile: str,
    gender: str,
    date_of_birth: Any = None,
    id_proof_type: str | None = None,
    id_proof_no: str | None = None,
) -> User:
    """Create a PASSENGER account; the ID proof number is validated then stored masked."""
    extra: dict[str, Any] = {"date_of_birth": date_of_birth}
    if id_proof_type and id_proof_no:
        try:
            clean = validate_id_proof(id_proof_type, id_proof_no)
        except ValueError as exc:
            raise ValidationFailed(str(exc), code="INVALID_ID_PROOF") from exc
        extra.update(id_proof_type=id_proof_type, id_proof_no=mask_id_proof(clean))
    return User.objects.create_user(
        email, password, full_name=full_name, mobile=mobile, gender=gender, **extra
    )


def record_session(user: User, request: HttpRequest) -> UserSession:
    """Insert a ``rail.user_sessions`` row for a login (ip, user agent, expiry)."""
    refresh_lifetime: timedelta = settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"]  # type: ignore[assignment]
    ip = request.META.get("REMOTE_ADDR") or None
    return UserSession.objects.create(
        session_id=uuid.uuid4(),
        user=user,
        ip_address=ip,
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:255] or None,
        expires_at=timezone.now() + refresh_lifetime,
    )


@transaction.atomic
def change_password(user: User, old_password: str, new_password: str) -> None:
    """Change the password and revoke every refresh token and session of the user.

    Raises:
        ValidationFailed: if the old password is wrong.
        django.core.exceptions.ValidationError: if the new password fails the validators.
    """
    if not user.check_password(old_password):
        raise ValidationFailed("Old password is incorrect.", code="WRONG_PASSWORD")
    validate_password(new_password, user)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)
    UserSession.objects.filter(user=user, revoked=False).update(revoked=True)
