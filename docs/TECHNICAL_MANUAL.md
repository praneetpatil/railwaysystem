# RailSeat Technical Manual

Concurrent Railway Seat Allocation and Reservation System

| | |
|---|---|
| Audience | Developers, maintainers, examiners, and operators of the system |
| Backend | Python 3.11+, Django 5.2, Django REST Framework, Celery, Django Channels |
| Frontend | React 18, TypeScript, Vite, TanStack Query, Tailwind CSS |
| Data | PostgreSQL 18 (schema `rail`), Redis 7 |
| Related files | `railapp/Documents/START.md` (quick start), `backend/README.md`, `infra/README.md`, `docs/PRODUCTION_CHECKLIST.md` |

---

## 1. Introduction

RailSeat lets passengers search trains, pick seats on a live seat map, pay, and receive an e-ticket.
Its central engineering problem is **concurrency**: many users compete for the same berth at the same
time, and the system must never sell one berth-segment twice.

Main capabilities:

- Train search between any two stations, with segment-aware availability and fares.
- Seat holds (default 10 minutes) with a live seat map updated over WebSockets.
- Payment through Razorpay, or a built-in fake gateway for development.
- Confirmed, RAC and waitlisted bookings; cancellation with refunds; FIFO promotion.
- E-ticket PDF with QR code, e-mail and SMS notifications.
- Four switchable locking strategies and three isolation levels, with logging of every transaction,
  lock event and deadlock, so strategies can be compared.
- Admin console, metrics, alerts and an invariant checker that proves the data is consistent.

## 2. System architecture

```
Browser (React SPA)
   |  HTTPS /api/v1/...        WebSocket /ws/...
   v
nginx (port 80)  ----------------------------------------------+
   |  /           -> frontend container (static React build)    |
   |  /api,/admin -> web (gunicorn + uvicorn workers, Django)   |
   |  /ws         -> web (Django Channels)                      |
   v                                                            |
Django (ASGI)  --- PostgreSQL (schema "rail", source of truth)  |
   |           --- Redis db0: cache, seat pre-locks, task locks |
   |           --- Redis db1: Celery broker and results         |
   |           --- Redis db2: Channels layer (live updates)     |
   v                                                            |
Celery worker + beat  (queues: critical, notifications, maintenance)
                                                                |
Prometheus <- /metrics        Grafana dashboards  <-------------+
```

Design principles:

1. **PostgreSQL is the single source of truth.** Redis is only a fast pre-filter (holds), a cache
   (availability), a message bus (Celery, Channels) and a lock store for periodic tasks. Losing Redis
   loses running holds and queued tasks but never booked data.
2. **Inventory is modelled per seat per route segment.** A seat is free for a journey only if it is
   free on every segment of that journey, which allows the same berth to be sold to different
   passengers on non-overlapping legs.
3. **Services own the business logic.** Views validate and serialize; every state change goes through
   a service function in `apps/<app>/services/`, executed inside `run_txn` (see section 5).
4. **Strategies are pluggable.** Booking code never locks rows itself; it calls the active strategy.

## 3. Repository layout

```
railway/
  backend/                Django project
    config/               settings (base, dev, prod, test), urls, asgi, celery
    apps/
      core/               enums, exceptions, schema migration, admin tables, task locks
      accounts/           users, roles, JWT auth, permissions, throttles
      catalog/            stations, trains, routes, search, availability, fares
      inventory/          train runs, coaches, seats, segment inventory, run opening
      booking/            holds, allocation, confirm, expiry, tickets, SMS
      waitlist/           RAC and waitlist queues, promotion, charting
      payments/           gateway (Razorpay / fake), payments, refunds, webhook
      concurrency/        run_txn, strategies, lock log, deadlock detection, config API
      realtime/           Channels consumers and publisher
      monitoring/         metrics, invariants, alerts, snapshots
    tests/                factories, concurrency proofs
    load/                 Locust files and strategy comparison
    reports/              comparison report, CSV and charts
  frontend/src/
    api/ features/ components/ routes/ hooks/ lib/ styles/ types/
  infra/                  docker-compose, nginx, prometheus, grafana
  docs/                   production checklist, this manual
  railapp/Documents/      specification, schema SQL, START.md
```

## 4. Data model

The schema is created by the SQL in `railapp/Documents/railway_reservation_schema_pg.sql`, executed by
migration `core/0001`. Django models are **unmanaged** (`managed = False`) and map onto schema `rail`
(the connection sets `search_path=rail,public`). Enumerations are native PostgreSQL types, mapped by
`PgEnumField` and mirrored in `apps/core/enums.py`. Extensions: `pgcrypto`, `btree_gist`.

Table groups:

| Group | Tables |
|---|---|
| Identity | `roles`, `users`, `user_sessions` |
| Catalog | `stations`, `trains`, `train_routes`, `train_running_days`, `travel_classes`, `quotas`, `coach_types`, `berth_layouts`, `train_coach_composition`, `fare_rules` |
| Runs and inventory | `train_runs`, `route_segments`, `run_coaches`, `seats`, `seat_segment_inventory`, `class_availability` |
| Booking | `booking_requests`, `seat_holds`, `seat_hold_items`, `bookings`, `booking_passengers`, `cancellations` |
| Waitlist | `waitlist_queue`, `promotion_history` |
| Payments | `payments`, `refunds` |
| Concurrency and audit | `transaction_log`, `audit_log`, `lock_events`, `deadlock_events` |
| Monitoring | `invariant_violations`, `metrics_snapshots`, `alerts`, `load_test_runs` |

Key concepts:

- **`seat_segment_inventory`** has one row per (seat, segment) of a run, with `status`
  (`AVAILABLE`, `HELD`, `BOOKED`, `BLOCKED`), `version`, `hold_id` and `passenger_id`. This is the
  table that all locking strategies protect.
- **`class_availability`** keeps per run/class/quota counters (RAC capacity, next RAC and WL numbers,
  WL limit). It is row-locked during promotion.
- **`seat_holds`** carry `expires_at`; a partial index serves the expiry job.
- **`bookings`** are identified by a PNR; **`booking_passengers`** carry the per-passenger status
  (`CNF`, `RAC`, `WL`, `CAN`) and seat.
- **`transaction_log`** and **`lock_events`** record each attempt of every booking transaction.

Roles: `PASSENGER`, `CLERK`, `ADMIN`, `OPS`.

## 5. The concurrency engine

### 5.1 `run_txn` (`apps/concurrency/txn.py`)

Every booking-path operation (`HOLD`, `BOOK`, `CANCEL`, `PROMOTE`, `EXPIRE`) runs through
`run_txn(txn_type, fn)`. Each attempt does:

1. `BEGIN`, then `SET TRANSACTION ISOLATION LEVEL <configured>`.
2. `SET LOCAL lock_timeout` (`CC_LOCK_TIMEOUT`, default 5 s) and `SET LOCAL rail.txn_id`.
3. Run `fn(ctx)`.

`transaction_log` and `lock_events` are written on a second, **autonomous database connection** named
`log`, so the record survives a rollback of the booking transaction. Retryable failures (SQLSTATE
`40001` serialization, `40P01` deadlock, `55P03` lock timeout, `57014` cancel, or a version conflict)
trigger a randomized back-off and a new attempt. Domain errors (`SeatTaken`, `NoSeatsAvailable`,
`HoldExpired`) are never retried. If retries are exhausted the API answers `TooMuchContention`.

### 5.2 Locking strategies (`apps/concurrency/strategies.py`)

| Strategy | Idea |
|---|---|
| `GLOBAL` | One table-level style lock for all booking work; simplest, lowest throughput |
| `FINE_GRAINED` (default) | `SELECT ... FOR UPDATE` on only the needed seat-segment rows, in `(seat_id, segment_no)` order, which prevents lock-order deadlocks |
| `PESSIMISTIC_2PL` | Acquire all locks first, release at commit (two-phase locking) |
| `OPTIMISTIC` | Read without locks, then update guarded by the row `version`; a mismatch raises `VersionConflict` and the transaction is retried |

Every strategy's `apply_update` is guarded: the row must still have the status (and, for
`OPTIMISTIC`, the version) that was read, so a stale read can never overwrite another booking.

The active strategy and isolation level (`READ_COMMITTED`, `REPEATABLE_READ`, `SERIALIZABLE`) are
held in `apps/concurrency/config.py`, initialised from `LOCK_STRATEGY` and `ISOLATION`, and can be
changed live by an admin through `PUT /api/v1/concurrency/config/`.

### 5.3 Deadlocks and lock waits

`deadlock_events` records deadlocks from the application wait-for graph (`waitfor.py`) and from
PostgreSQL itself. `GET /api/v1/concurrency/live-waits/` shows who is waiting for whom right now.

## 6. Booking lifecycle

```
search -> seat map -> HOLD (10 min) -> passenger details -> pay -> CONFIRMED + PNR
                          |                                  |
                          | expires / released               +-> payment fails -> hold released
                          v
                   seats AVAILABLE again

No seats: RAC position, else waitlist position, else REGRET (NoSeatsAvailable)
Cancel -> refund -> promotion: RAC -> CNF, WL -> RAC (FIFO)
```

1. **Search** (`catalog/services/search.py`, `availability.py`). Availability for a journey
   `from_seq -> to_seq` requires AVAILABLE on every segment. Results are cached in Redis for 30 s under
   `avail:{run}:{class}:{quota}:{from}:{to}` and invalidated in `transaction.on_commit` after every
   hold, booking, cancellation, expiry and promotion.
2. **Hold** (`booking/services/hold.py`). Redis `seatlock:*` keys (`SET NX EX`) filter obvious
   conflicts cheaply. The authoritative step is `run_txn("HOLD")`, which locks the rows, marks them
   `HELD` with a `hold_id`, creates `seat_holds` and `seat_hold_items`, and quotes the fare.
   `allocation.py` chooses seats honoring berth preference and keeping a group together where possible.
3. **Pay** (`payments`). `POST /payments/order/` creates the order, the client pays, and either
   `POST /payments/verify/` or the Razorpay webhook marks the payment successful. A hold must have at
   least `MIN_PAYMENT_SECONDS_LEFT` (30 s) remaining.
4. **Confirm** (`booking/services/confirm.py`). `run_txn("BOOK")` converts `HELD` to `BOOKED`, creates
   the booking and a PNR. RAC and waitlist rules are documented in the module docstring: RAC
   positions pair up on side-lower berths, WL numbers rise to `wl_limit`, positions are never
   renumbered.
5. **Notify**. `booking.send_ticket_email` and `booking.send_sms` run on the `notifications` queue.
   The PDF ticket (`ticket.py`, WeasyPrint, QR by `segno`) is at `/bookings/{pnr}/ticket.pdf`.
6. **Cancel and refund** (`waitlist/services/cancel.py`, `payments`). Cancellation frees inventory,
   creates a refund row and queues promotion.
7. **Promotion** (`waitlist/services/promote.py`). Strictly FIFO by `queue_position`, all inside one
   `PROMOTE` transaction that holds the `class_availability` lock, so two workers cannot promote the
   same passenger.
8. **Expiry** (`booking/services/expire.py`). A beat task releases holds whose TTL has passed.

## 7. Background jobs (Celery)

Queues: `critical` (must run within seconds), `notifications`, `maintenance`. Workers use
`acks_late`, `prefetch_multiplier = 1`, soft limit 90 s, hard limit 120 s. Each periodic task takes a
Redis lock `beat:<name>`, so overlapping runs are skipped. The schedule is stored in
django-celery-beat (data migration `core/0005`) and can be edited in the Django admin.

| Task | Queue | Every | Purpose |
|---|---|---|---|
| `booking.expire_holds` | critical | 30 s | Release expired holds |
| `payments.retry_confirmations` | critical | 60 s | Confirm bookings whose payment succeeded but confirmation failed |
| `waitlist.promote` | critical | on demand | Promote RAC / WL passengers |
| `monitoring.snapshot_metrics` | maintenance | 15 s | Store a metrics snapshot |
| `monitoring.run_invariant_checks` | maintenance | 60 s | Check data invariants |
| `monitoring.evaluate_alerts` | maintenance | on demand | Evaluate alert rules |
| `payments.process_refunds` | maintenance | 2 min | Retry pending refunds |
| `waitlist.prepare_charts` | maintenance | 5 min | Chart runs departing within 4 hours |
| `inventory.open_runs` | maintenance | 10 min | Open runs whose booking window has started |
| `monitoring.cleanup_logs` | maintenance | 02:30 IST daily | Delete lock events older than 14 days |
| `booking.send_ticket_email`, `booking.send_sms` | notifications | on demand | Ticket e-mail and SMS |

Every task writes one JSON log line (`task`, `task_id`, `state`, `duration_ms`, `result`).

## 8. Real-time layer

| URL | Audience | Messages |
|---|---|---|
| `/ws/runs/<run_id>/coaches/<run_coach_id>/?from=SBC&to=UBL[&token=<jwt>]` | anyone (a token adds `is_mine`) | `snapshot`, then `seat.update` / `seat.batch` |
| `/ws/me/?token=<jwt>` | authenticated users | `user.event`: BOOKING_CONFIRMED, HOLD_EXPIRED, WAITLIST_PROMOTED, PAYMENT_FAILED, PAYMENT_REFUNDED, BOOKING_CANCELLED |

- Clients send `{"type":"ping"}` every 25 s and receive `pong`; silent sockets are closed after
  `WS_IDLE_TIMEOUT_SECONDS` (70 s) with code 4408.
- Updates carry a strictly increasing `version`; clients ignore anything older.
- Close codes: 4400 bad request, 4401 unauthorized, 4404 not found, 4408 idle.
- The channel layer is Redis db 2 (in-memory during tests). Server code publishes through
  `apps/realtime/publish.py` after commit.

## 9. REST API

Interactive documentation: `/api/docs/` (Swagger UI); schema: `/api/schema/`. All routes are under
`/api/v1/`. Authentication is JWT (`Authorization: Bearer <access>`).

| Prefix | Main endpoints |
|---|---|
| `auth/` | `register/`, `login/`, `refresh/`, `logout/`, `me/`, `change-password/` |
| `catalog/` | `stations`, `trains/search`, run and train detail, `fare` |
| `inventory/` | `runs/<id>/coaches/`, `admin/runs/`, `admin/runs/<id>/open/`, seat blocking |
| `booking/` | `holds/`, `holds/<id>/`, `waitlist/`, `bookings/`, `bookings/<pnr>/`, `bookings/<pnr>/cancel/`, `bookings/<pnr>/ticket.pdf`, `pnr-status/<pnr>/` |
| `payments/` | `order/`, `verify/`, `webhook/`, `fake/complete/` |
| `concurrency/` | `config/`, `lock-events/`, `deadlocks/`, `live-waits/` |
| `monitoring/` | `summary/`, `alerts/`, `alerts/<id>/ack/`, `invariants/`, `invariants/run/`, `snapshots/` |

Other endpoints: `/healthz`, `/metrics` (Prometheus, IP allow list), `/admin/` (Django admin),
`/silk/` (development only).

Errors use a uniform JSON body from `apps/core/exceptions.py` with a stable `code`
(for example `NO_ACTIVE_ACCOUNT`, `SEAT_TAKEN`, `HOLD_EXPIRED`, `NO_SEATS_AVAILABLE`,
`SERVICE_UNAVAILABLE`). The frontend relies on these codes.

## 10. Security

- **Authentication:** `djangorestframework-simplejwt`; access token 15 min, refresh token 7 days,
  rotated and blacklisted after use. The frontend refreshes automatically, except for login,
  register and refresh calls.
- **Authorization:** role classes in `accounts/permissions.py` (`IsPassenger`, `IsClerk`, `IsAdmin`,
  `IsOps`). Admins can change strategy and block seats; ops can view.
- **Passwords:** minimum length, common-password check, and a letters-and-digits validator.
- **Rate limits** (per scope, overridable by `THROTTLE_*`): anonymous 60/min, user 300/min,
  login 10/min, PNR lookup 30/min, register 5/min. Throttle counters live in Redis, so **a stopped
  Redis makes the login endpoint return HTTP 500**.
- **Payments:** the webhook verifies the Razorpay signature; the fake-payment endpoint returns 404
  unless `PAYMENT_MODE=fake`.
- **Transport:** in production set `SECURE_SSL_REDIRECT`, `SECURE_COOKIES`, `SECURE_HSTS_SECONDS`;
  nginx adds security headers and a Content-Security-Policy. See `docs/PRODUCTION_CHECKLIST.md`.

## 11. Monitoring and consistency

- **Metrics:** `django-prometheus` plus custom counters (`apps/monitoring/metrics.py`) exposed at
  `/metrics`. Prometheus scrapes them; the "Railway" Grafana dashboard is provisioned.
- **Alerts:** rules in `apps/monitoring/alerts.py` raise alerts for invariant violations, deadlocks
  per minute (`ALERT_DEADLOCKS_PER_MINUTE`), p95 latency (`ALERT_LATENCY_P95_MS`), stuck holds and
  waitlist backlog growth (`WL_BACKLOG_GROWTH`). Admins acknowledge them in the console.
- **Invariant checker** (`apps/monitoring/invariants.py`): one SQL query per invariant type.
  Detects `DOUBLE_BOOKING`, `CNF_WITHOUT_SEAT`, capacity mismatch, orphaned holds and similar
  conditions. New violations are stored, raise an alert and increment
  `rail_invariant_violation_total`; resolved ones are closed automatically. The target value in
  production is **zero**.
- **Logging:** JSON on stdout (`python-json-logger`), level from `LOG_LEVEL`.

## 12. Frontend

Single-page app in `frontend/src`, organized by feature (`features/auth`, `search`, `seatmap`,
`booking`, `bookings`, `pnr`, `admin`). Main libraries: React Query for server state, React Hook
Form with Zod for forms, Axios (`api/client.ts`) with token refresh, Recharts for the admin charts,
`qrcode` for ticket QR codes, Tailwind for styling.

Routes:

| Path | Page |
|---|---|
| `/login`, `/register` | Authentication |
| `/search` | Train search |
| `/runs/:runId/seats` | Live seat map |
| `/book/:holdId/passengers`, `/book/:holdId/pay` | Passenger details, payment |
| `/book/waitlist` | RAC / waitlist booking |
| `/bookings`, `/booking/:pnr` | My bookings, booking detail |
| `/pnr` | PNR status lookup |
| `/account` | Profile and password |
| `/admin/runs`, `/admin/runs/:runId`, `/admin/strategy`, `/admin/metrics`, `/admin/alerts`, `/admin/deadlocks`, `/admin/invariants` | Admin console |

The Vite dev server (port 5173, or the next free port) proxies `/api` and `/ws` to the backend at
`VITE_BACKEND_URL` (default `http://localhost:8000`). API types are generated from the OpenAPI schema
into `src/api/schema.d.ts` (`npm run gen:api`).

## 13. Configuration reference

Settings modules: `config.settings.dev`, `prod`, `test`. Values come from environment variables
(`backend/.env` locally, the repository-root `.env` for Docker).

| Variable | Default | Meaning |
|---|---|---|
| `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` | | Django basics |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | `railway`, `postgres`, , `localhost`, `5432` | PostgreSQL |
| `DB_CONN_MAX_AGE` | `0` | Keep at 0 under ASGI (connections are per thread) |
| `REDIS_URL` | `redis://localhost:6379` | db0 cache, db1 Celery, db2 Channels |
| `HOLD_TTL_SECONDS` | `600` | Hold lifetime |
| `LOCK_STRATEGY`, `ISOLATION` | `FINE_GRAINED`, `READ_COMMITTED` | Initial concurrency settings |
| `CC_LOCK_TIMEOUT` | `5s` | PostgreSQL `lock_timeout` per transaction |
| `PAYMENT_MODE` | `fake` | `fake` or `razorpay` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | | Razorpay credentials |
| `FAKE_PAYMENT_FAIL_PCT`, `FAKE_PAYMENT_DELAY_MS` | `0`, `0` | Fake gateway behaviour |
| `MIN_PAYMENT_SECONDS_LEFT` | `30` | Minimum hold time left to start payment |
| `EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL`, `SMS_GATEWAY` | console | Notifications |
| `THROTTLE_ANON/USER/LOGIN/PNR/REGISTER` | see section 10 | Rate limits |
| `INVARIANT_HOLD_GRACE_SECONDS` | `45` | Grace before an expired hold counts as orphaned |
| `ALERT_*`, `WL_BACKLOG_GROWTH`, `METRICS_ALLOWED_IPS` | | Alert thresholds, `/metrics` allow list |
| `WS_IDLE_TIMEOUT_SECONDS` | `70` | Idle WebSocket timeout |
| `FRONTEND_URL`, `CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS` | | Origins |

Time zone is `Asia/Kolkata`; Celery runs in UTC.

## 14. Installation and operation

### 14.1 Local development (Windows, PowerShell)

Prerequisites: PostgreSQL 18 on 5432, Redis on 6379, Node.js 20+, Python venv at `railway\venv`.

```powershell
# one-time
cd backend
copy .env.example .env                       # set DB_PASSWORD
..\venv\Scripts\python -m pip install -e ".[dev]"
psql -U postgres -c "CREATE DATABASE railway ENCODING 'UTF8'"   # must be EMPTY
..\venv\Scripts\python manage.py migrate
..\venv\Scripts\python manage.py seed_demo

# every session (four terminals)
docker start redis                             # or: docker run -d --name redis -p 6379:6379 redis:7
..\venv\Scripts\python -m uvicorn config.asgi:application --reload --port 8000
..\venv\Scripts\python -m celery -A config worker --pool=solo -l info
..\venv\Scripts\python -m celery -A config beat -l info
cd ..\frontend; npm install; npm run dev       # http://localhost:5173
```

Health checks: `GET /healthz`, `GET /api/docs/`. Demo accounts are listed in `START.md`.

### 14.2 Docker (full stack)

```powershell
copy .env.example .env            # set SECRET_KEY and the three passwords
make up                           # docker compose --env-file .env -f infra/docker-compose.yml up -d --build
```

Services: `postgres`, `redis`, `migrate` (one-shot), `web`, `celery-worker`, `celery-beat`,
`frontend`, `nginx`, `prometheus`, `grafana`, and `flower` with `--profile debug`. App at
`http://localhost`, Grafana at `:3000`, Prometheus at `:9090`. Stop with `make down`.

### 14.3 Backups and production

Follow `docs/PRODUCTION_CHECKLIST.md`: daily `pg_dump`, Redis append-only persistence, TLS,
`SEED=0`, live Razorpay keys and webhook, alert delivery, no Flower, no load-test throttle overrides.

## 15. Testing

```powershell
cd backend
.\tasks.ps1 test-fast      # pytest -m "not slow"
.\tasks.ps1 test           # everything incl. concurrency proofs, coverage >= 85 %  (20-40 min)
cd ..\frontend
npm run lint; npm run typecheck; npm run test; npm run build
```

- Backend tests use factory_boy factories and scenario builders (`make_open_run`, `make_hold`,
  `make_booking`) that go through the real services. Use `purge_world()` to remove committed data,
  because the unmanaged `rail` tables are not flushed by Django.
- **No-double-booking proofs** (`tests/concurrency/test_no_double_booking.py`) on real PostgreSQL:
  200 attempts for one seat under all 4 strategies x 3 isolation levels (exactly one winner);
  overlapping-range contention over five seats; and a 30-second mixed storm. Each ends with
  `run_all_checks()` reporting no violations.
- For 100+ concurrent threads raise `max_connections` to 300 in `postgresql.conf`; override the
  thread count with `CC_TEST_THREADS`.
- Frontend: Vitest, Testing Library and MSW; coverage with `npm run test:cov`.
- CI (`.github/workflows/ci.yml`): lint, tests with coverage gate, image builds.

### Load testing

```powershell
..\venv\Scripts\python manage.py seed_load_users 1000     # load0001@load.test ... / Load@12345
# lift rate limits first (THROTTLE_* in .env.example)
.\tasks.ps1 compare        # all four strategies, writes reports/strategy_comparison.md/.csv + PNGs
```

Findings: use `DB_CONN_MAX_AGE=0` under ASGI; the load script restores the original strategy when
done.

## 16. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Login or any API call returns **500**; log shows `Error 10061 connecting to localhost:6379` | Redis is not running. Start it (`docker start redis`). Login throttling needs Redis |
| Docker Desktop stays on "Starting the Docker Engine" | Stuck WSL2 VM. Quit Docker Desktop, run `wsl --shutdown`, start it again |
| `404` on `/api/auth/login/` | Routes live under `/api/v1/` |
| `Port 8000 already in use` | Stop the other process, or run uvicorn on another port and set `$env:VITE_BACKEND_URL` |
| Frontend opens on 5174 | Another Vite instance holds 5173; stop one |
| Live seat map shows "Offline" | Redis down, or uvicorn not installed with `uvicorn[standard]` (no WebSocket library) |
| Ticket PDF returns 503 | WeasyPrint needs the GTK/Pango runtime (MSYS2 `mingw-w64-x86_64-pango` on Windows) |
| Tickets, expiry and promotion never happen | Celery worker or beat not running |
| `too many clients already` | `DB_CONN_MAX_AGE` above 0 under ASGI, or `max_connections` too low |
| `migrate` fails because schema `rail` already has objects | Use a fresh empty database |
| `ENOSPC` from npm or tests | Drive C: is full; free space or point `TEMP`/`TMP` elsewhere |
| Duplicate scheduled tasks | Two copies of beat are running; keep exactly one |

## 17. Glossary

| Term | Meaning |
|---|---|
| PNR | Passenger Name Record, the booking reference |
| CNF / RAC / WL | Confirmed / Reservation Against Cancellation / Waitlisted |
| Run | One dated departure of a train |
| Segment | The leg between two consecutive stops; inventory is tracked per segment |
| Hold | Temporary seat reservation while the user fills details and pays |
| Strategy | The row-locking approach used for inventory updates |
| Invariant | A rule the data must always satisfy (for example, no seat-segment has two owners) |
