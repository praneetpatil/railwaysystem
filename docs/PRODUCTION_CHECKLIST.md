# Production checklist

Go through this before pointing real users at the system. `make up` gives you a working stack on
localhost with test-friendly defaults; none of those defaults are safe on the internet.

## Secrets and configuration

- [ ] `DEBUG=False` (the compose stack uses `config.settings.prod`, where it is forced off). Silk is a
      development tool and is only installed in `config.settings.dev`; never run `dev` in production.
- [ ] `SECRET_KEY` comes from the environment, is long and random
      (`python -c "import secrets; print(secrets.token_urlsafe(50))"`), and is not the example value.
- [ ] `ALLOWED_HOSTS` lists only your domain(s) plus `web` (needed for Prometheus inside the compose
      network). No `*`.
- [ ] `CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` are your real `https://` origins, nothing else.
- [ ] `DB_PASSWORD` and `GRAFANA_PASSWORD` changed from the example values. The `.env` file is not in git
      and is readable only by the deploy user.
- [ ] `SEED=0`. Demo users (`admin@rail.test` ...) have well-known passwords: delete them, or never
      load them, and create real admin / ops accounts instead.

## HTTPS and cookies

- [ ] Terminate TLS in front of the `nginx` service (cloud load balancer, or add a certificate to
      `infra/nginx/nginx.conf`) and pass `X-Forwarded-Proto: https`.
- [ ] `SECURE_SSL_REDIRECT=true`, `SECURE_COOKIES=true` (secure cookies) and
      `SECURE_HSTS_SECONDS=31536000`. Session and CSRF cookies are `HttpOnly` (set in `prod.py`).
- [ ] Check the security headers with an online scanner after deploying. The Content-Security-Policy
      in `nginx.conf` already allows Razorpay Checkout and nothing else external.

## Payments (Razorpay)

- [ ] `PAYMENT_MODE=razorpay` with **live** `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
- [ ] `RAZORPAY_WEBHOOK_SECRET` set, and the dashboard webhook pointing at
      `https://<your domain>/api/v1/payments/webhook/` for `payment.captured`, `payment.failed` and
      `refund.processed`. Send one test event and confirm it is accepted.
- [ ] Fake payment endpoint returns 404 (it is disabled whenever `PAYMENT_MODE` is not `fake`): verify.

## Data

- [ ] **PostgreSQL backups**: a daily `pg_dump` cron (or managed-database snapshots) with off-host
      copies, for example
      `0 2 * * * docker compose exec -T postgres pg_dump -U postgres -Fc railway > /backups/railway-$(date +\%F).dump`.
      Test a restore on another machine at least once.
- [ ] The `pgdata` volume is on durable storage. Remember the 18+ image keeps data under
      `/var/lib/postgresql/18/docker`.
- [ ] **Redis persistence**: the compose file starts Redis with `--appendonly yes` and a volume.
      Holds, the active strategy and the Celery queues live there; losing it drops running holds.
- [ ] `max_connections` in the database is above (gunicorn workers x 2) + Celery concurrency + headroom
      (the compose file sets 300). `DB_CONN_MAX_AGE` stays `0` under ASGI.

## Observability and operations

- [ ] **Log retention**: container logs are JSON on stdout. Ship them somewhere (Loki, CloudWatch, ...) or
      set Docker's `max-size` / `max-file` log options so disks do not fill up.
- [ ] Grafana is reachable only from your network (compose binds it to `127.0.0.1:3000`; put it behind
      a VPN or authenticated proxy if you expose it). Prometheus likewise (`127.0.0.1:9090`).
- [ ] `/metrics` is only reachable from internal networks (checked in `nginx.conf` and in
      `METRICS_ALLOWED_IPS`). Note that Docker Desktop makes host requests look internal: on a real
      server, test `curl https://<domain>/metrics` from outside and expect 403.
- [ ] Alerts in `infra/prometheus/alerts.yml` go somewhere a human sees (Alertmanager / e-mail / chat).
- [ ] The invariant panel in Grafana shows 0 violations; investigate any non-zero value immediately.
- [ ] Flower (`--profile debug`) is **not** running in production.

## Limits and abuse

- [ ] **Rate limits reviewed**: defaults are 60/min anonymous, 300/min per user, 10/min login,
      30/min PNR lookup, 5/min registration. The `THROTTLE_*` overrides used for load tests must not be
      set in production.
- [ ] `client_max_body_size 2m` in nginx is enough for your largest request.
- [ ] Hold time (`HOLD_TTL_SECONDS`), the booking window and the Tatkal opening times match the policy
      you actually want.

## Release hygiene

- [ ] CI is green on the commit you deploy (lint, tests with coverage >= 85 %, image builds).
- [ ] Images are tagged with the commit SHA (the CI pushes `latest` and `<sha>` to GHCR); deploy the SHA.
- [ ] `docker compose up -d` is run with the migrate step: it applies migrations and collects static
      files before the web containers start.
- [ ] After deploying: search a train, hold seats in two browsers (each sees the other's hold within a
      second), pay in a live test, download the e-ticket PDF, cancel and watch the refund and waitlist
      promotion.
