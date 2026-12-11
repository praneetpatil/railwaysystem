# Requires GNU make (optional on Windows: use tasks.ps1 instead).
PY ?= ../venv/Scripts/python.exe
SCHEMA_SQL = db/railway_reservation_schema_pg.sql

.PHONY: install up down migrate seed run worker beat test test-fast cov lint fmt schema load seed-load load-mixed load-hotseat compare

install:
	$(PY) -m pip install -e ".[dev]"

up:
	docker compose -f ../infra/docker-compose.yml up -d redis

down:
	docker compose -f ../infra/docker-compose.yml down

migrate:
	$(PY) manage.py migrate

seed:
	$(PY) manage.py seed_demo   # command is added in Module 2

run:
	$(PY) -m uvicorn config.asgi:application --reload --port 8000

worker:
	$(PY) -m celery -A config worker --pool=solo -l info

beat:
	$(PY) -m celery -A config beat -l info

# Everything, including the slow concurrency proofs (~20 min). Coverage must stay >= 85 %.
test:
	$(PY) -m pytest --cov=apps --cov-report=term-missing:skip-covered --cov-fail-under=85

# Without the slow concurrency scenarios (a few minutes).
test-fast:
	$(PY) -m pytest -m "not slow"

cov:
	$(PY) -m pytest --cov=apps --cov-report=term-missing --cov-report=html

# --- load testing (server running, rate limits lifted: see .env.example) ---
seed-load:
	$(PY) manage.py seed_load_users 1000

load-mixed:
	$(PY) -m locust -f load/locustfile.py --headless -u 100 -r 20 -t 2m --host http://localhost:8000 --csv reports/csv/mixed

load-hotseat:
	LOAD_SCENARIO=hotseat $(PY) -m locust -f load/locustfile.py --headless -t 2m --host http://localhost:8000 --csv reports/csv/hotseat

compare:
	$(PY) -m load.compare_strategies --host http://localhost:8000 --users 100 --minutes 1

lint:
	$(PY) -m ruff check .
	$(PY) -m black --check .
	$(PY) -m mypy apps config

fmt:
	$(PY) -m ruff check --fix .
	$(PY) -m black .

schema:
	$(PY) manage.py spectacular --file ../frontend/openapi.json --format openapi-json

# Load the raw SQL with psql instead of migrations (rarely needed; see README).
load:
	PGCLIENTENCODING=UTF8 psql -v ON_ERROR_STOP=1 -U postgres -f $(SCHEMA_SQL)
