"""Core views: health check."""

from django.db import connection
from django_redis import get_redis_connection
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response


def check_db() -> str:
    """Return "ok" if PostgreSQL answers a trivial query."""
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return "ok"
    except Exception as exc:  # noqa: BLE001 - report any failure
        return f"error: {type(exc).__name__}"


def check_redis() -> str:
    """Return "ok" if Redis answers PING."""
    try:
        get_redis_connection("default").ping()
        return "ok"
    except Exception as exc:  # noqa: BLE001
        return f"error: {type(exc).__name__}"


@extend_schema(
    responses={
        200: {
            "type": "object",
            "properties": {"db": {"type": "string"}, "redis": {"type": "string"}},
        }
    },
    summary="Health check",
    auth=[],
)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([])
def healthz(request: Request) -> Response:
    """Real DB and Redis checks; 200 when both are ok, otherwise 503."""
    body = {"db": check_db(), "redis": check_redis()}
    healthy = all(v == "ok" for v in body.values())
    return Response(body, status=200 if healthy else 503)
