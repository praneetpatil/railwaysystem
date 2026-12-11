# Railway backend (Module 1: scaffolding)

## Prerequisites
- Python 3.11+ (spec targets 3.14; 3.11 is what is installed locally), venv at `..\venv`
- PostgreSQL 18.3 running natively on Windows (service `postgresql-x64-18`, port 5432)
- Redis 7: Docker Desktop (WSL2) or Memurai, reachable at `redis://localhost:6379`

## Local setup (PowerShell)
```powershell
cd backend
copy .env.example .env          # then set DB_PASSWORD
..\venv\Scripts\python.exe -m pip install -e ".[dev]"
psql -U postgres -c "CREATE DATABASE railway ENCODING 'UTF8'"   # empty DB; migration 0001 creates schema "rail"
..\venv\Scripts\python.exe manage.py migrate
..\venv\Scripts\python.exe -m uvicorn config.asgi:application --reload
```
Make equivalents (`make install|migrate|run|test|lint`) are mirrored in `.\tasks.ps1`.

Notes:
- Use a **fresh, empty** database for Django. Migration `core/0001` runs the schema SQL
  (minus its `DROP/CREATE DATABASE` and `\connect` lines); it fails if `rail` already has objects.
- Passwords containing `@` are fine in `.env` because the DB is configured with separate variables.
- Celery on Windows: `celery -A config worker --pool=solo`.
- For 100/200-thread concurrency tests raise `max_connections` to 300 in `postgresql.conf`.
- Check: `GET /healthz`, `GET /api/docs/`.

## Concurrency tests and PostgreSQL connections
`apps/concurrency/tests/test_engine.py` races many threads for one seat under every
strategy x isolation level. PostgreSQL's default `max_connections = 100` limits how many
threads can run; the test uses as many as the server allows (up to 100). For the full
100 threads (and Locust runs) set `max_connections = 300` in
`C:\Program Files\PostgreSQL\18\data\postgresql.conf` and restart the
`postgresql-x64-18` service. Override the count with the `CC_TEST_THREADS` environment variable.

## E-ticket PDF (WeasyPrint) on Windows
WeasyPrint needs the GTK/Pango runtime. On Windows install MSYS2 (https://www.msys2.org), then
`pacman -S mingw-w64-x86_64-pango` and add `C:\msys64\mingw64\bin` to `PATH` (or set
`WEASYPRINT_DLL_DIRECTORIES`). Without it `/api/v1/booking/bookings/{pnr}/ticket.pdf` answers 503
`SERVICE_UNAVAILABLE`, the ticket e-mail is sent without the attachment, and the PDF test is skipped
with that reason. In Docker the Linux image has the libraries.

## Background jobs (Celery + beat)
Three queues: `critical` (expire holds, promotion, confirmation retries), `notifications` (e-mail, SMS)
and `maintenance` (open runs, charts, invariant checks, refunds, metrics, log cleanup).
The schedule lives in django-celery-beat (data migration `core/0005`); every periodic task takes a
Redis lock `beat:<name>` so overlapping runs are skipped.

```powershell
# Windows development (pool=solo; run each in its own terminal)
..\venv\Scripts\python.exe -m celery -A config worker -Q critical,notifications,maintenance --pool=solo -l info
..\venv\Scripts\python.exe -m celery -A config beat -l info
```
Every task logs one JSON line (`task`, `task_id`, `state`, `duration_ms`, `result`) on the `celery.tasks` logger.

Optional monitoring UI (wired into Docker Compose in Module 16, profile `debug`):
`pip install flower` then `celery -A config flower --port=5555`.

## Real-time (Django Channels)
Run the ASGI server with `uvicorn config.asgi:application --reload`. Sockets:

| URL | Who | Messages |
|---|---|---|
| `/ws/runs/<run_id>/coaches/<run_coach_id>/?from=SBC&to=UBL[&token=<jwt>]` | anyone (token adds `is_mine`) | `snapshot`, then `seat.update` / `seat.batch` |
| `/ws/me/?token=<jwt>` | authenticated (else close 4401) | `user.event` (BOOKING_CONFIRMED, HOLD_EXPIRED, WAITLIST_PROMOTED, PAYMENT_FAILED, PAYMENT_REFUNDED, BOOKING_CANCELLED) |

Clients send `{"type":"ping"}` every 25 s and get `{"type":"pong","ts":...}`; sockets silent for 70 s are closed
with code 4408. Updates carry a strictly increasing `version`; ignore anything older than what you have.
Close codes: 4400 bad request, 4401 unauthorized, 4404 not found, 4408 idle. The channel layer is Redis db 2
(in-memory in tests). Tests need `daphne` only because `channels.testing` imports it.

## Testing and load testing (Module 15)

```text
make test         # everything incl. the slow concurrency proofs, coverage >= 85 %   (~20-40 min)
make test-fast    # pytest -m "not slow"
make cov          # HTML coverage report in htmlcov/
```

* `tests/factories.py` - factory_boy factories (users, stations, trains, routes, payments, alerts,
  snapshots ...) and scenario builders that go through the real services:
  `make_open_run(coaches={"SL": 2})`, `make_hold(...)`, `make_booking(run, from, to, pax=2)`.
  Remove committed data with `purge_world()` (the unmanaged `rail` tables are not flushed).
* `tests/concurrency/test_no_double_booking.py` - the proof, on the real PostgreSQL:
  1. one seat, 200 attempts to hold **and** confirm it (fake payment), all 4 strategies x all 3
     isolation levels: exactly 1 winner, every other attempt fails cleanly;
  2. five seats, 200 attempts on overlapping ranges A>C, B>D, C>E: no segment ever has two owners;
  3. a 30 second storm of holds, confirmations, cancellations, RAC / waitlist bookings and promotions.
  Each scenario ends with `run_all_checks()` returning no violations. PostgreSQL allows 100
  connections, so the 200 attempts run on a pool of 28 threads (the first 28 are released together by a
  barrier so they really collide; the rest follow).

### Load tests

```text
python manage.py seed_load_users 1000          # load0001@load.test ... / Load@12345
# start the API with the rate limits lifted (THROTTLE_* in .env.example)
make load-mixed                                # Browser 6 : Booker 3 : Canceller 1
make load-hotseat                              # 4 hot berths, 0 -> 500 users in 60 s
make compare                                   # all four strategies, writes reports/
```

`load/compare_strategies.py` switches the strategy with `PUT /concurrency/config`, books on a fresh
run per strategy (`make_load_run`), runs Locust headless, records a `rail.load_test_runs` row and
writes `reports/strategy_comparison.md`, `.csv` and three PNG charts. It restores the original
strategy when it finishes.

### Notes from the load tests

* `DB_CONN_MAX_AGE` now defaults to **0**. Under ASGI every request runs in a fresh thread and a
  persistent connection belongs to its thread, so with `60` connections piled up until PostgreSQL
  answered "too many clients already" (seen at only 15 users). Use `60` only under WSGI.
* Rate limits can be lifted per scope with `THROTTLE_ANON` / `_USER` / `_LOGIN` / `_PNR` for load tests.
