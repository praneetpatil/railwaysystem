"""Locust scenarios for the railway reservation API (Module 15).

Run the mixed workload (Browser 6 : Booker 3 : Canceller 1)::

    locust -f load/locustfile.py --headless -u 100 -r 10 -t 2m --host http://localhost:8000 --csv reports/csv/mixed

Run the Tatkal-style burst, everyone fighting for the same 4 berths, ramping 0 -> 500 users in
60 seconds (``HotSeatShape``)::

    LOAD_SCENARIO=hotseat locust -f load/locustfile.py --headless -t 2m --host http://localhost:8000

Prerequisites: ``manage.py seed_load_users 1000`` and the server started with the rate limits
lifted (``THROTTLE_*`` in ``.env.example``). Environment:

* ``LOAD_RUN_ID`` run to book on (default 1), ``LOAD_FROM`` / ``LOAD_TO`` station codes
  (default SBC / BGM), ``LOAD_CLASS`` travel class (default 2A), ``LOAD_DATE`` search date.
* ``LOAD_SCENARIO`` = ``mixed`` (default) or ``hotseat``.
* ``LOAD_USERS`` number of seeded users to cycle through (default 1000).

A lost race (``SEAT_TAKEN``, ``NO_SEATS``, ``BUSY``, ...) is the system working as designed, so it is
reported to Locust as a success; the server's own abort and deadlock counters are in
``/monitoring/summary``.
"""

import itertools
import os
import random
import uuid
from typing import Any

from locust import HttpUser, LoadTestShape, between, events, task

RUN_ID = int(os.environ.get("LOAD_RUN_ID", "1"))
FROM = os.environ.get("LOAD_FROM", "SBC")
TO = os.environ.get("LOAD_TO", "BGM")
CLASS = os.environ.get("LOAD_CLASS", "2A")
DATE = os.environ.get("LOAD_DATE", "")
SCENARIO = os.environ.get("LOAD_SCENARIO", "mixed")
USER_COUNT = int(os.environ.get("LOAD_USERS", "1000"))
PASSWORD = os.environ.get("LOAD_PASSWORD", "Load@12345")

#: Expected, clean answers when a request loses a race.
CLEAN = {
    "SEAT_TAKEN",
    "NO_SEATS",
    "BUSY",
    "HOLD_EXPIRED",
    "HOLD_NOT_ACTIVE",
    "HOLD_EXPIRING",
    "CONFLICT",
    "ACTIVE_HOLD_EXISTS",
}

_user_counter = itertools.count(0)
HOT_SEATS: list[int] = []


@events.test_start.add_listener
def pick_hot_seats(environment: Any, **_: Any) -> None:
    """Find 4 free berths of one coach: the 'hot' seats of the burst scenario."""
    if SCENARIO != "hotseat" or not environment.host:
        return
    import requests

    base = environment.host.rstrip("/") + "/api/v1"
    coaches = requests.get(
        f"{base}/inventory/runs/{RUN_ID}/coaches/",
        params={"from": FROM, "to": TO, "class": CLASS},
        timeout=30,
    ).json()
    seat_map = requests.get(
        f"{base}/inventory/runs/{RUN_ID}/coaches/{coaches[0]['run_coach_id']}/seatmap/",
        params={"from": FROM, "to": TO},
        timeout=30,
    ).json()
    free = [
        b["seat_id"]
        for b in seat_map["berths"]
        if b["status"] == "AVAILABLE" and b["quota_code"] == "GN"
    ]
    HOT_SEATS[:] = free[:4]


class RailUser(HttpUser):
    """Base class: logs in as one of the seeded load users."""

    abstract = True
    wait_time = between(0.2, 1.0)
    token: str = ""
    email: str = ""

    def on_start(self) -> None:
        n = next(_user_counter) % USER_COUNT + 1
        self.email = f"load{n:04d}@load.test"
        self.login()

    def login(self) -> None:
        with self.client.post(
            "/api/v1/auth/login/",
            json={"email": self.email, "password": PASSWORD},
            name="POST /auth/login",
            catch_response=True,
        ) as r:
            if r.status_code == 200:
                self.token = r.json()["access"]
            else:
                r.failure(f"login {r.status_code}")

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def api(self, method: str, path: str, name: str, **kw: Any) -> Any:
        """Call the API; a clean domain error counts as success, anything else as failure."""
        headers = {**self.auth, **kw.pop("headers", {})}
        with self.client.request(
            method, f"/api/v1{path}", headers=headers, name=name, catch_response=True, **kw
        ) as r:
            if r.status_code == 401:
                self.login()
                r.failure("401 (re-login)")
            elif r.status_code < 400:
                r.success()
            else:
                try:
                    code = r.json().get("error", {}).get("code")
                except ValueError:
                    code = None
                if code in CLEAN:
                    r.success()
                else:
                    r.failure(f"{r.status_code} {code}")
            return r

    # --- shared steps --------------------------------------------------------------------------
    def book(self, seat_ids: list[int] | None = None) -> str | None:
        """hold -> order -> fake payment. Returns the PNR or None when the race was lost."""
        body: dict[str, Any] = {
            "run_id": RUN_ID,
            "from_station": FROM,
            "to_station": TO,
            "class_code": CLASS,
            "quota_code": "GN",
            "passengers": [
                {"name": "Load Test", "age": 30, "gender": "M", "berth_preference": "NONE"}
            ],
        }
        if seat_ids:
            body["seat_ids"] = seat_ids
        else:
            body["auto_allocate"] = True
        hold = self.api(
            "POST",
            "/booking/holds/",
            "POST /booking/holds",
            json=body,
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )
        if hold.status_code not in (200, 201):
            return None
        hold_id = hold.json()["hold_id"]
        order = self.api(
            "POST",
            "/payments/order/",
            "POST /payments/order",
            json={"hold_id": hold_id, "method": "UPI"},
        )
        if order.status_code != 201:
            return None
        paid = self.api(
            "POST",
            "/payments/fake/complete/",
            "POST /payments/fake/complete",
            json={"payment_id": order.json()["payment_id"], "outcome": "success"},
        )
        return paid.json().get("pnr") if paid.status_code == 200 else None


class Browser(RailUser):
    """Looks around: search and seat maps (weight 6)."""

    weight = 6 if SCENARIO != "hotseat" else 0
    abstract = SCENARIO == "hotseat"

    @task(3)
    def search(self) -> None:
        params = {"from": FROM, "to": TO, "date": DATE or "2030-01-01"}
        self.api("GET", "/catalog/trains/search/", "GET /catalog/trains/search", params=params)

    @task(2)
    def coaches(self) -> None:
        self.api(
            "GET",
            f"/inventory/runs/{RUN_ID}/coaches/",
            "GET /inventory/runs/:id/coaches",
            params={"from": FROM, "to": TO, "class": CLASS},
        )

    @task(2)
    def seat_map(self) -> None:
        r = self.api(
            "GET",
            f"/inventory/runs/{RUN_ID}/coaches/",
            "GET /inventory/runs/:id/coaches",
            params={"from": FROM, "to": TO, "class": CLASS},
        )
        if r.status_code == 200 and r.json():
            coach = random.choice(r.json())["run_coach_id"]
            self.api(
                "GET",
                f"/inventory/runs/{RUN_ID}/coaches/{coach}/seatmap/",
                "GET /inventory/runs/:id/coaches/:id/seatmap",
                params={"from": FROM, "to": TO},
            )


class Booker(RailUser):
    """search -> hold -> fake pay -> confirm (weight 3)."""

    weight = 3 if SCENARIO != "hotseat" else 0
    abstract = SCENARIO == "hotseat"

    @task
    def book_a_seat(self) -> None:
        self.api(
            "GET",
            "/catalog/trains/search/",
            "GET /catalog/trains/search",
            params={"from": FROM, "to": TO, "date": DATE or "2030-01-01"},
        )
        self.book()


class Canceller(RailUser):
    """Cancels one of its own bookings (weight 1); books first when it has none."""

    weight = 1 if SCENARIO != "hotseat" else 0
    abstract = SCENARIO == "hotseat"
    pnrs: list[str]

    def on_start(self) -> None:
        super().on_start()
        self.pnrs = []

    @task
    def cancel_one(self) -> None:
        if not self.pnrs:
            pnr = self.book()
            if pnr:
                self.pnrs.append(pnr)
            return
        pnr = self.pnrs.pop()
        self.api(
            "POST",
            f"/booking/bookings/{pnr}/cancel/",
            "POST /booking/bookings/:pnr/cancel",
            json={},
        )


class HotSeat(RailUser):
    """Everybody goes for the same 4 berths at once (the 10:00 Tatkal burst)."""

    weight = 1
    abstract = SCENARIO != "hotseat"
    wait_time = between(0.05, 0.3)

    @task
    def grab(self) -> None:
        if not HOT_SEATS:
            return
        self.book([random.choice(HOT_SEATS)])


if SCENARIO == "hotseat":

    class HotSeatShape(LoadTestShape):  # type: ignore[misc]
        """Ramp 0 -> 500 users in 60 s, then hold until the run time (``-t``) ends."""

        ramp_seconds = 60
        peak = int(os.environ.get("LOAD_PEAK_USERS", "500"))

        def tick(self) -> tuple[int, float] | None:
            users = min(self.peak, max(1, int(self.peak * self.get_run_time() / self.ramp_seconds)))
            return users, max(1.0, self.peak / self.ramp_seconds)
