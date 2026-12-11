# How to start RailSeat

Backend commands run from `backend\`, frontend commands from `frontend\` (PowerShell).

## 1. Prerequisites

- **PostgreSQL 18** on `localhost:5432`. The credentials are already in `backend/.env` (git-ignored).
- **Redis** (required: holds, seat locks, the Celery broker and live updates all use it).
  A portable Redis is in `tools\redis`: start it with `.\tasks.ps1 redis` (from `backend\`) and keep
  that terminal open. `REDIS_URL` must use `127.0.0.1`, not `localhost` (that adds ~2 s per connection
  on Windows because this Redis listens on IPv4 only).
- Python virtual environment: already at `..\venv`.
- Node.js 20+.

## 2. Backend

```powershell
cd backend
..\venv\Scripts\python manage.py migrate
..\venv\Scripts\python manage.py seed_demo      # demo trains, runs and users

# API + WebSockets
..\venv\Scripts\python -m uvicorn config.asgi:application --reload --port 8000

# two more terminals: tickets, hold expiry, promotions, monitoring
..\venv\Scripts\python -m celery -A config worker --pool=solo -l info
..\venv\Scripts\python -m celery -A config beat -l info
```

Shortcuts: `.\tasks.ps1 run`, `.\tasks.ps1 worker`, `.\tasks.ps1 beat`.

## 3. Frontend

```powershell
cd frontend
npm install
npm run dev          #  http://localhost:5173(proxies /api and /ws to the backend)
```

## 4. Log in

| Role | Email | Password |
|---|---|---|
| Passenger | p1@rail.test | Pass@123 |
| Admin | admin@rail.test | Admin@123 |
| Ops | ops@rail.test | Ops@12345 |

- Payments run in **fake mode** by default: the payment page shows "Simulate success / failure".
- The admin console is at `/admin` (admins can change strategy and block seats; ops can view).

## Useful commands

| What | Command |
|---|---|
| Backend tests (fast) | `.\tasks.ps1 test-fast` |
| Backend tests (all, with coverage) | `.\tasks.ps1 test` |
| Frontend lint / typecheck / tests / build | `npm run lint`, `npm run typecheck`, `npm run test`, `npm run build` |
| Frontend coverage | `npm run test:cov` |
| Regenerate API types | `..\venv\Scripts\python manage.py spectacular --format openapi-json --file ..\frontend\openapi.json`, then `npm run gen:api` |
| Load-test users | `..\venv\Scripts\python manage.py seed_load_users 1000` |
| Compare locking strategies | `.\tasks.ps1 compare` (server running, rate limits lifted: see `backend/.env.example`) |

## Troubleshooting

- **Port 8000 already in use** (for example by `manage.py runserver`): stop that process, or start
  uvicorn on another port and run the frontend with
  `$env:VITE_BACKEND_URL="http://localhost:8010"; npm run dev`.
- **`ENOSPC: no space left on device`** from npm or the tests: drive C: is full (temp files and the
  npm cache live there). Free some space, or set `TEMP` and `TMP` to a folder on another drive.
- **Ticket PDF returns 503**: WeasyPrint needs the GTK/Pango runtime (see `backend/README.md`).
  Everything else works without it.
- **Live seat map shows "Offline"**: check that Redis is running and that uvicorn was installed
  with `uvicorn[standard]` (it provides the WebSocket library).

## Run everything in Docker (one command)

```powershell
copy .env.example .env      # then edit SECRET_KEY and the three passwords
make up                     # or: docker compose --env-file .env -f infra/docker-compose.yml up -d --build
```

- App: http://localhost  - Grafana: http://localhost:3000  - Prometheus: http://localhost:9090
- Needs Docker Desktop running and a few GB of free disk space for the images.
- Stop with `make down`; follow logs with `make logs`. Details: `infra/README.md`.
- Before going live read `docs/PRODUCTION_CHECKLIST.md`.
