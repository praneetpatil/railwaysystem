# Windows equivalent of the Makefile. Usage: .\tasks.ps1 <target>
param([Parameter(Position = 0)][string]$Target = "test")
$ErrorActionPreference = "Stop"
$py = Join-Path $PSScriptRoot "..\venv\Scripts\python.exe"
$psql = "C:\Program Files\PostgreSQL\18\bin\psql.exe"

switch ($Target) {
  "install" { & $py -m pip install -e ".[dev]" }
  "up"      { docker compose -f ..\infra\docker-compose.yml up -d redis }
  "down"    { docker compose -f ..\infra\docker-compose.yml down }
  "redis"   {
    # Portable Redis for Windows (no Docker/installer): ..\tools\redis
    $r = Join-Path $PSScriptRoot "..\tools\redis"
    # MSYS2 build: pass relative paths, it misreads Windows backslash paths
    Push-Location $r
    try { & .\redis-server.exe redis.conf --port 6379 --bind 127.0.0.1 --dir . } finally { Pop-Location }
  }
  "migrate" { & $py manage.py migrate }
  "seed"    { & $py manage.py seed_demo }
  "run"     { & $py -m uvicorn config.asgi:application --reload --port 8000 }
  "worker"  { & $py -m celery -A config worker --pool=solo -l info }
  "beat"    { & $py -m celery -A config beat -l info }
  "test"      { & $py -m pytest --cov=apps --cov-report=term-missing:skip-covered --cov-fail-under=85 }
  "test-fast" { & $py -m pytest -m "not slow" }
  "cov"       { & $py -m pytest --cov=apps --cov-report=term-missing --cov-report=html }
  "seed-load" { & $py manage.py seed_load_users 1000 }
  "compare"   { & $py -m load.compare_strategies --host http://localhost:8000 --users 100 --minutes 1 }
  "lint"    { & $py -m ruff check .; & $py -m black --check .; & $py -m mypy apps config }
  "fmt"     { & $py -m ruff check --fix .; & $py -m black . }
  "schema"  { & $py manage.py spectacular --file ..\frontend\openapi.json --format openapi-json }
  "load"    {
    $env:PGCLIENTENCODING = "UTF8"
    & $psql -v ON_ERROR_STOP=1 -U postgres -f db\railway_reservation_schema_pg.sql
  }
  default   { Write-Error "Unknown target '$Target'" }
}
