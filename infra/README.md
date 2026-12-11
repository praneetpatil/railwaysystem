# Infra

| Path | What |
|---|---|
| `docker-compose.yml` | The whole stack: postgres, redis, migrate (one-shot), web, celery-worker, celery-beat, frontend, nginx, prometheus, grafana (+ flower with `--profile debug`) |
| `nginx/nginx.conf` | Edge proxy on port 80: `/` -> React, `/api/` and `/admin/` -> Django, `/ws/` -> WebSockets (75 s read timeout), `/static/`, `/metrics` (internal networks only), security headers, gzip |
| `prometheus/` | Scrape config and alert rules |
| `grafana/` | Provisioned data source and the "Railway" dashboard |

```text
cp .env.example .env            # repository root; set the three passwords and SECRET_KEY
make up                         # or: docker compose --env-file .env -f infra/docker-compose.yml up -d --build
```

Then open http://localhost (app), http://localhost:3000 (Grafana) and http://localhost:9090
(Prometheus). Demo users are loaded when `SEED=1` (see `START.md`).

Compose reads its `${VARIABLES}` from the file given with `--env-file`, which is why the commands
always pass `--env-file .env` (the compose file lives in `infra/`, the `.env` at the repository root).

Before going live read [`docs/PRODUCTION_CHECKLIST.md`](../docs/PRODUCTION_CHECKLIST.md).
