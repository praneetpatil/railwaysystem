"""WebSocket authentication: ``?token=<access JWT>`` in the query string."""

from typing import Any
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import User


@database_sync_to_async  # type: ignore[untyped-decorator]
def _user_for_token(raw: str) -> Any:
    """The active user the access token belongs to, or ``AnonymousUser``."""
    try:
        token = AccessToken(raw)  # type: ignore[arg-type]
        user = User.objects.select_related("role").get(pk=token["user_id"])
    except (TokenError, User.DoesNotExist, KeyError, ValueError, TypeError):
        return AnonymousUser()
    return user if user.is_active else AnonymousUser()


class JwtAuthMiddleware(BaseMiddleware):  # type: ignore[misc]
    """Sets ``scope["user"]`` from the ``token`` query parameter (anonymous if missing/invalid)."""

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> Any:
        """Authenticate, then run the wrapped application."""
        params = parse_qs(scope.get("query_string", b"").decode())
        raw = (params.get("token") or [""])[0]
        scope = {**scope, "user": await _user_for_token(raw) if raw else AnonymousUser()}
        return await super().__call__(scope, receive, send)
