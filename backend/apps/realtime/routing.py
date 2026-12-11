"""WebSocket routes (prefix /ws/, decision D12)."""

from typing import Any

from django.urls import re_path

from apps.realtime.consumers import SeatMapConsumer, UserConsumer

websocket_urlpatterns: list[Any] = [
    re_path(r"^ws/runs/(?P<run_id>\d+)/coaches/(?P<run_coach_id>\d+)/$", SeatMapConsumer.as_asgi()),
    re_path(r"^ws/me/$", UserConsumer.as_asgi()),
]
