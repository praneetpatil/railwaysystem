# RailSeat – Concurrent Railway Seat Reservation System

Indian-Railways-style booking app. **Core rule: no seat segment may ever be double-booked under
any concurrency load.** Every change to `seat_segment_inventory` must lock rows or use version
checks, and must be logged.

## Layout

- `backend/` – Django 6.1 + DRF, Channels, Celery. Apps in `backend/apps/`: core, accounts,
  catalog, inventory, booking, waitlist, payments, realtime, concurrency, monitoring.
  Settings: `backend/config/settings/{base,dev,test,prod}.py`. Secrets in `backend/.env` (git-ignored).
- `frontend/` – React 18 + TypeScript + Vite + Tailwind + TanStack Query.
- `infra/` – Docker Compose, Nginx, Prometheus, Grafana.
- `docs/` – user/technical manuals, install guide, production checklist.
- `railapp/Documents/` – **the spec**: `Railway Reservation System – Detailed Module-wise
  Implementation Prompts.md` (Block A rules, Block B global decisions D1–D14, Block C UI design,
  Modules 1–16, final verification checklist), `START.md`, and the schema SQL.
  The rest of `railapp/` (manage.py, db.sqlite3) is an old scaffold, not the app.
- `venv/` – Python virtualenv used by the backend. `tools/redis/` – portable Redis for Windows.

## Running locally (Windows, PowerShell; one terminal per service)

PostgreSQL 18 runs as the Windows service `postgresql-x64-18` (port 5432). Docker is **not**
installed, so `make up` and the Grafana items can't be used here.

```powershell
cd D:\railway\backend
.\tasks.ps1 redis      # Redis on 6379 (tools\redis)
.\tasks.ps1 run        # uvicorn config.asgi:application --reload --port 8000
.\tasks.ps1 worker     # celery worker --pool=solo
.\tasks.ps1 beat       # celery beat

cd D:\railway\frontend
npm run dev            # http://localhost:5173, proxies /api and /ws to :8000
```

Other targets: `.\tasks.ps1 migrate | seed | test | test-fast | lint | fmt | schema | compare`.
Paste each command on one line; PowerShell fails on a wrapped `--reload --port 8000` fragment.

Demo logins: `p1@rail.test` / `Pass@123` (passenger), `admin@rail.test` / `Admin@123`,
`ops@rail.test` / `Ops@12345`. Payments run in fake mode (simulate success/failure).
`seed_demo` creates runs only 7–8 days ahead; runs exist through 28 Jan 2027 (added with
`inventory.services.create_run` / `open_run`), so add more after that.

## Checks

- Backend: `.\tasks.ps1 lint` (ruff, black, mypy strict) and `.\tasks.ps1 test` (coverage ≥ 85%).
- Frontend: `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build`.
- After API changes: `.\tasks.ps1 schema`, then `npm run gen:api` in `frontend/`.
- Tests flush Redis. Test settings must keep Redis on db 14 (Celery) / 15 (cache), never the dev
  server's db 0–2, or running tests wipes live holds. If a pytest run is killed midway, rerun
  with `--create-db`.

## Rules (from the spec – follow them)

- Schema `rail` from `railway_reservation_schema_pg.sql` is the source of truth for names.
  Models are `managed = False`; schema changes go only in `RunSQL` migrations in `core`.
- Business logic lives in `<app>/services.py` (or a `services/` package); views, serializers,
  tasks and consumers call services.
- Booking-path services (hold, confirm, cancel, promote, expire) run through
  `concurrency.run_txn(...)`; the active strategy comes from `concurrency.services.get_active_config()`.
- Journey from stop F to T uses `segment_no >= F AND segment_no < T`. No EXCLUDE constraint.
- Real-time broadcasts go through `realtime.publish.*` inside `transaction.on_commit()`.
- API under `/api/v1/`, WebSockets under `/ws/`, docs at `/api/docs/`.
- Errors: `{"error": {"code": "...", "message": "...", "details": {...}}}`.
- UTC timestamps in the API, Asia/Kolkata in the UI. Money is NUMERIC(10,2) rupees; paise only
  at the Razorpay boundary. Fares only via `catalog.services.fare.quote_fare()`.
- Typed Python with docstrings on public functions; use pathlib; LF line endings.
- Don't change an earlier module's public API; add a new function instead.

## Status

All 16 modules are built and the app runs locally. Final checklist (2026-11-26): items 2–9
verified except that item 6 ran under `max_connections = 100` (needs 300 for a true 200 threads;
load runs also fail with "too many clients" until it is raised). Item 7 used a threaded hot-seat
script instead of Locust, because Windows Application Control blocks gevent's DLL (and mypy's).
Item 1 needs Docker. A full backend test run is still outstanding.

Windows gotchas already fixed in settings: `REDIS_URL` uses `127.0.0.1` (localhost costs ~2 s per
connection), the channel layer has `socket_timeout: 30` (redis-py 8's 5 s default killed every
WebSocket), and `CELERY_TASK_QUEUES` makes a plain `celery worker` read all three queues.
