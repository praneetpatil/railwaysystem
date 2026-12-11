# Copy and Install RailSeat on Another Windows Laptop

Copy the **source only**, then rebuild the environments on the new laptop. The `venv` folder and
`node_modules` are not portable between machines.

## 1. Copy the project (old laptop)

Zip the `railway` folder without the generated folders:

```powershell
cd e:\Django_Projects
$ex = 'venv','node_modules','__pycache__','.mypy_cache','.pytest_cache','.ruff_cache','htmlcov','staticfiles','dist'
robocopy railway C:\Temp\railway_copy /E /XD $ex /XF .coverage
Compress-Archive C:\Temp\railway_copy C:\Temp\railway.zip
```

Move the zip by USB or cloud and unzip it on the new laptop (for example `D:\railway`).

> `backend\.env` contains your database password and is included in the copy. Keep the zip private,
> or leave `.env` out and recreate it from `.env.example`.

## 2. Install the software (new laptop)

| Software | Notes |
|---|---|
| Python 3.11 or newer | Tick "Add python.exe to PATH" |
| Node.js 20 or newer | |
| PostgreSQL 18 | Remember the `postgres` password; port 5432 |
| Redis | Docker Desktop: `docker run -d --name redis -p 6379:6379 redis:7`, or install Memurai (no Docker needed) |
| MSYS2 with pango (optional) | Only for ticket PDFs; see `backend/README.md` |

## 3. Set up the backend

```powershell
cd D:\railway
python -m venv venv
cd backend
..\venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env          # skip if you copied .env; set DB_PASSWORD
psql -U postgres -c "CREATE DATABASE railway ENCODING 'UTF8'"   # must be empty
..\venv\Scripts\python manage.py migrate
..\venv\Scripts\python manage.py seed_demo
```

If `psql` is not found, add `C:\Program Files\PostgreSQL\18\bin` to PATH, or create the empty
database in pgAdmin.

## 4. Set up the frontend

```powershell
cd D:\railway\frontend
npm install
```

## 5. Run the application

Make sure Redis is running, then open four terminals:

```powershell
# Terminal 1: API and WebSockets   (in D:\railway\backend)
..\venv\Scripts\python -m uvicorn config.asgi:application --reload --port 8000

# Terminal 2: Celery worker        (in D:\railway\backend)
..\venv\Scripts\python -m celery -A config worker --pool=solo -l info

# Terminal 3: Celery beat          (in D:\railway\backend)
..\venv\Scripts\python -m celery -A config beat -l info

# Terminal 4: frontend             (in D:\railway\frontend)
npm run dev
```

Open http://localhost:5173 and sign in:

| Role | Email | Password |
|---|---|---|
| Passenger | p1@rail.test | Pass@123 |
| Admin | admin@rail.test | Admin@123 |
| Ops | ops@rail.test | Ops@12345 |

## Optional: move your existing data

`seed_demo` creates fresh demo data. To bring over the current data instead, dump it on the old laptop:

```powershell
pg_dump -U postgres -Fc railway -f railway.dump
```

On the new laptop, create the empty `railway` database, then restore **instead of** running
`migrate` and `seed_demo`:

```powershell
pg_restore -U postgres -d railway --no-owner railway.dump
```

## Alternative: Docker only

With Docker Desktop installed you do not need Python, Node, PostgreSQL or Redis:

```powershell
cd D:\railway
copy .env.example .env          # set SECRET_KEY and the three passwords
docker compose --env-file .env -f infra/docker-compose.yml up -d --build
```

Open http://localhost. The first build downloads several GB.

## Common problems

| Problem | Fix |
|---|---|
| PowerShell blocks `tasks.ps1` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `migrate` fails: schema `rail` already has objects | The database was not empty; drop and recreate it |
| Login returns 500 | Redis is not running |
| Port 8000 or 5432 already in use | Stop the other program or use another port |
| Docker Desktop stuck on "Starting the Docker Engine" | Quit it, run `wsl --shutdown`, start it again |

See also: [START.md](../railapp/Documents/START.md), [TECHNICAL_MANUAL.md](TECHNICAL_MANUAL.md),
[USER_MANUAL.md](USER_MANUAL.md).
