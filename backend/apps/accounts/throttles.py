"""Auth throttles (counted in the Redis-backed Django cache)."""

from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView


class LoginRateThrottle(SimpleRateThrottle):
    """10/min per IP + email (rate comes from ``DEFAULT_THROTTLE_RATES['login']``)."""

    scope = "login"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        """Key on client IP and the submitted email."""
        email = ""
        if isinstance(request.data, dict):
            email = str(request.data.get("email", "")).strip().lower()
        return self.cache_format % {
            "scope": self.scope,
            "ident": f"{self.get_ident(request)}:{email}",
        }


class RegisterThrottle(SimpleRateThrottle):
    """5/min per IP."""

    scope = "register"

    def get_cache_key(self, request: Request, view: APIView) -> str:
        """Key on client IP."""
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
