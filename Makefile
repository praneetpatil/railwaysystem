# Repository-level shortcuts. (GNU make; on Windows without make, run the docker compose
# commands shown here directly, or use backend/tasks.ps1 for the backend-only tasks.)
COMPOSE = docker compose --env-file .env -f infra/docker-compose.yml
BACKEND_PY ?= venv/Scripts/python

.PHONY: up down logs migrate seed test load compare schema env ps

env:
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example - edit the secrets before going live")

# Build and start everything: http://localhost (app), :3000 (Grafana), :9090 (Prometheus)
up: env
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100 web celery-worker celery-beat

# Re-run migrations (they also run on every `make up`)
migrate:
	$(COMPOSE) run --rm migrate sh -c "python manage.py migrate --noinput"

# Load the demo trains, runs and users
seed:
	$(COMPOSE) run --rm migrate python manage.py seed_demo

# Backend tests (local virtualenv, needs PostgreSQL; see backend/README.md)
test:
	$(MAKE) -C backend test

# Load test against the running stack: 1000 users, then a 100-user mixed workload
load:
	$(COMPOSE) exec web python manage.py seed_load_users 1000
	cd backend && $(BACKEND_PY:%=../%) -m locust -f load/locustfile.py --headless -u 100 -r 20 -t 2m --host http://localhost --csv reports/csv/mixed

# Compare the four locking strategies (writes backend/reports/strategy_comparison.md)
compare:
	$(MAKE) -C backend compare

# Regenerate the OpenAPI file and the frontend's TypeScript types
schema:
	$(MAKE) -C backend schema
	cd frontend && npm run gen:api
