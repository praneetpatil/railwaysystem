"""WebSocket consumers: live seat maps and personal events.

* ``/ws/runs/<run_id>/coaches/<run_coach_id>/?from=SBC&to=UBL[&token=<jwt>]`` - anyone may watch;
  sends a ``snapshot`` first, then ``seat.update`` / ``seat.batch`` messages.
* ``/ws/me/?token=<jwt>`` - authenticated users only (close code 4401 otherwise).

Both answer ``{"type": "ping"}`` with ``{"type": "pong", "ts": ...}`` and close sockets that
stay silent for ``WS_IDLE_TIMEOUT_SECONDS`` (70 s) with code 4408; clients ping every 25 s.
"""

import asyncio
import json
import time
from typing import Any

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings
from django.utils import timezone
from rest_framework.utils.encoders import JSONEncoder

from apps.core.exceptions import DomainError
from apps.inventory.services import get_seat_map, resolve_journey
from apps.realtime import publish

CLOSE_BAD_REQUEST = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_NOT_FOUND = 4404
CLOSE_IDLE = 4408

_open_connections = 0


def connection_count() -> int:
    """Number of currently open sockets in this process (the ``rail_ws_connections`` gauge)."""
    return _open_connections


class BaseConsumer(AsyncJsonWebsocketConsumer):  # type: ignore[misc]
    """Shared ping/pong, idle timeout and JSON encoding (datetimes, decimals)."""

    last_seen: float
    _watchdog: asyncio.Task[None] | None = None

    @classmethod
    async def encode_json(cls, content: Any) -> str:
        """JSON with ISO datetimes."""
        return json.dumps(content, cls=JSONEncoder)

    async def _opened(self) -> None:
        global _open_connections
        _open_connections += 1
        self.last_seen = time.monotonic()
        self._watchdog = asyncio.create_task(self._idle_watchdog())

    async def _idle_watchdog(self) -> None:
        timeout = float(settings.WS_IDLE_TIMEOUT_SECONDS)
        interval = float(settings.WS_IDLE_CHECK_SECONDS)
        while True:
            await asyncio.sleep(interval)
            if time.monotonic() - self.last_seen > timeout:
                await self.close(code=CLOSE_IDLE)
                return

    async def receive_json(self, content: Any, **kwargs: Any) -> None:
        """Handle client messages: ``ping`` -> ``pong``; anything counts as activity."""
        self.last_seen = time.monotonic()
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"type": "pong", "ts": timezone.now().isoformat()})

    async def disconnect(self, code: int) -> None:
        """Stop the watchdog and leave the groups."""
        global _open_connections
        if self._watchdog is not None:
            self._watchdog.cancel()
            self._watchdog = None
            _open_connections = max(_open_connections - 1, 0)
        for group in getattr(self, "groups_joined", []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def _join(self, group: str) -> None:
        self.groups_joined = [*getattr(self, "groups_joined", []), group]
        await self.channel_layer.group_add(group, self.channel_name)

    # channel-layer handlers (message "type" with dots becomes underscores)
    async def seat_update(self, event: dict[str, Any]) -> None:
        """Forward a ``seat.update`` message."""
        await self.send_json(event["payload"])

    async def seat_batch(self, event: dict[str, Any]) -> None:
        """Forward a ``seat.batch`` message."""
        await self.send_json(event["payload"])

    async def user_event(self, event: dict[str, Any]) -> None:
        """Forward a ``user.event`` message."""
        await self.send_json(event["payload"])


class SeatMapConsumer(BaseConsumer):
    """Live seat map of one coach for one journey."""

    async def connect(self) -> None:
        """Join the coach group, then send the snapshot (or an error and close)."""
        kwargs = self.scope["url_route"]["kwargs"]
        run_id, coach_id = int(kwargs["run_id"]), int(kwargs["run_coach_id"])
        params = _query(self.scope)
        await self.accept()
        await self._opened()
        await self._join(publish.seatmap_group(run_id, coach_id))
        from_code, to_code = params.get("from", "").upper(), params.get("to", "").upper()
        if not from_code or not to_code:
            await self.send_json(
                {"type": "error", "code": "BAD_REQUEST", "message": "from and to are required"}
            )
            await self.close(code=CLOSE_BAD_REQUEST)
            return
        version = publish.next_version()  # taken before reading: later updates always win
        user = self.scope.get("user")
        user_id = user.pk if user is not None and user.is_authenticated else None
        try:
            data = await _snapshot(run_id, coach_id, from_code, to_code, user_id)
        except DomainError as exc:
            await self.send_json({"type": "error", "code": exc.code, "message": exc.message})
            await self.close(code=CLOSE_NOT_FOUND if exc.http_status == 404 else CLOSE_BAD_REQUEST)
            return
        await self.send_json({"type": "snapshot", "version": version, "data": data})


class UserConsumer(BaseConsumer):
    """Personal events of the authenticated user."""

    async def connect(self) -> None:
        """Reject anonymous sockets (4401), otherwise join ``user_<id>``."""
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=CLOSE_UNAUTHORIZED)
            return
        await self.accept()
        await self._opened()
        await self._join(publish.user_group(user.pk))


def _query(scope: dict[str, Any]) -> dict[str, str]:
    from urllib.parse import parse_qs

    return {k: v[0] for k, v in parse_qs(scope.get("query_string", b"").decode()).items()}


@database_sync_to_async  # type: ignore[untyped-decorator]
def _snapshot(
    run_id: int, coach_id: int, from_code: str, to_code: str, user_id: int | None
) -> dict[str, Any]:
    from_seq, to_seq = resolve_journey(run_id, from_code, to_code)
    data = get_seat_map(run_id, coach_id, from_seq, to_seq, user_id)
    data.update({"from": from_code, "to": to_code, "from_seq": from_seq, "to_seq": to_seq})
    return data
