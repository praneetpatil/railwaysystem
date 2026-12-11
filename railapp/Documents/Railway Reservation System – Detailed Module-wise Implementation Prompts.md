# Railway Reservation System – Detailed Module-wise Implementation Prompts

Nov 22, 2026 · @Prakash R Patil

## How to use this document

Run the 16 module prompts in order, each in the same Claude Code session on one repository. Start every prompt with Block A (Master Context) and Block B (Global Decisions), then paste the module prompt. Do not start the next module until that module's "Done when" checks pass.

These prompts expand the short version and fix the places where it disagreed with the project's actual database (`railway_reservation_schema_pg.sql`). Those fixes are listed in Block B so Claude never has to guess.

1. Paste Block A + Block B + the module prompt.
2. Let Claude write the code, then run `make lint test`.
3. Check every item under "Done when". If one fails, reply: "Item N of Done when fails with \<error>. Fix it without changing other modules' public APIs."
4. Commit with message `feat(mNN): <module name>` and move on.

## Block A – Master Context (paste at the top of every prompt)

```text
PROJECT: "Concurrent Railway Seat Allocation and Reservation System" (Indian Railways style).
CORE RULE: No seat-segment may ever be double-booked under any concurrency load. Every change
that touches seat_segment_inventory must lock rows or use version checks, and must be logged.

BACKEND: Python 3.14, Django 6.1.x, Django REST Framework 3.15, PostgreSQL 18.3 (psycopg 3; local dev on Windows x86_64),
Redis 7 (django-redis), Celery 5.4 + django-celery-beat, Django Channels 4 + channels-redis,
djangorestframework-simplejwt (with token_blacklist), drf-spectacular, django-filter,
django-environ, django-cors-headers, Razorpay Python SDK (test mode), WeasyPrint (e-ticket PDF),
Gunicorn + Uvicorn workers (ASGI), Nginx, Docker Compose, GitHub Actions,
pytest-django, factory_boy, pytest-cov, Locust, django-silk (dev only),
django-prometheus, Prometheus + Grafana.

FRONTEND: React 18 + TypeScript 5 (Vite 5), Tailwind CSS 3, TanStack Query 5, React Router 6,
axios, react-hook-form + zod, openapi-typescript, lucide-react icons, sonner (toasts),
Vitest + React Testing Library.

DATABASE: PostgreSQL schema "rail" defined by the file railway_reservation_schema_pg.sql
(I will give it to you; it is the single source of truth for table names, column names,
enum types, constraints, triggers, views and functions).

DJANGO APPS: core, accounts, catalog, inventory, booking, waitlist, payments, realtime,
concurrency, monitoring.

CODING RULES (apply to every module):
- Typed Python (mypy --strict clean for app code) with docstrings on public functions.
- Business logic only in <app>/services.py (or <app>/services/ package). Views, serializers,
  tasks and consumers call services; they never run raw seat logic themselves.
- Return COMPLETE files. Never write "...", "rest unchanged" or TODO placeholders.
- For each module deliver: models (if any), migrations, serializers, views, urls, services,
  admin, OpenAPI annotations (extend_schema), pytest tests, and the list of new dependencies.
- Error responses always use this JSON shape:
  {"error": {"code": "SEAT_TAKEN", "message": "Human readable text", "details": {...}}}
- All timestamps are timezone-aware UTC in the API (ISO 8601); the UI shows Asia/Kolkata.
- Money is NUMERIC(10,2) rupees in the database; convert to paise only at the Razorpay boundary.
- Finish every answer with: (1) files created/changed, (2) commands to run, (3) how this
  module connects to earlier modules.
```

## Block B – Global Decisions (paste after Block A in every prompt)

These decisions remove every known conflict between the short prompts and the real schema. Claude must follow them exactly.

```text
GLOBAL DECISIONS – FOLLOW EXACTLY, DO NOT REINTERPRET

D1  Schema ownership. The SQL file creates the schema. Migration core/0001_rail_schema runs it
    with migrations.RunSQL, after stripping the DROP DATABASE / CREATE DATABASE / \connect lines.
    All rail tables are mapped by Django models with Meta.managed = False and
    db_table = "<table_name>" (search_path is rail,public). Later schema changes are made
    ONLY with RunSQL migrations in core, never by editing the original SQL file.

D2  Composite keys. Use Django 6.1 models.CompositePrimaryKey for train_routes,
    train_running_days, berth_layouts, train_coach_composition, route_segments,
    seat_segment_inventory, class_availability and seat_hold_items.

D3  Enums. Every PostgreSQL enum gets a Python TextChoices class in core/enums.py with
    identical values (gender_t, id_proof_t, train_type_t, berth_t, berth_pref_t, run_status_t,
    seat_status_t, request_type_t, channel_t, request_status_t, hold_status_t, booking_status_t,
    pax_status_t, queue_type_t, pay_method_t, pay_status_t, refund_status_t, txn_type_t,
    lock_strategy_t, isolation_t, txn_status_t, abort_reason_t, entity_t, lock_event_t,
    deadlock_src_t, invariant_t, severity_t, alert_src_t). Model fields are
    core.fields.PgEnumField(enum_name="seat_status_t", choices=SeatStatus.choices), a CharField
    subclass whose db_type() returns the enum name. psycopg 3 sends str as "unknown", so
    PostgreSQL casts it to the enum automatically.

D4  Double-booking guard. The schema stores ONE ROW PER (seat_id, segment_no) in
    seat_segment_inventory. A journey from stop_seq F to stop_seq T uses segment_no F..T-1
    (segment_no >= F AND segment_no < T). The PRIMARY KEY plus the chk_ssi_state CHECK plus
    row locks prevent double booking. Do NOT add an EXCLUDE USING gist constraint for seats;
    it is not needed with this per-segment design.

D5  Users. accounts.User maps rail.users (managed=False) and extends AbstractBaseUser.
    Migration core/0002 adds columns: last_login TIMESTAMPTZ NULL. Map password to
    db_column="password_hash" (Django's hasher format, not pgcrypto crypt). USERNAME_FIELD =
    "email". Roles come from rail.roles: PASSENGER, CLERK, ADMIN, OPS (use CLERK, not
    COUNTER_CLERK). Do not use PermissionsMixin; implement has_perm/has_module_perms as
    "role in {ADMIN}" and is_staff as a property (role in {ADMIN, OPS}). id_proof_no is stored
    masked (only last 4 characters visible, e.g. XXXXXXXX1234).

D6  Holds. HOLD_TTL_SECONDS = 600 (setting, env-overridable). seat_holds.request_id is NOT
    NULL, so every hold first inserts a booking_requests row (request_type BOOK, channel WEB)
    whose request_uuid equals the client's Idempotency-Key header when given.

D7  PNR. Use the schema default (pnr_seq, 10 digits starting 4100000000). No extra check digit.

D8  Payments. Migration core/0003 adds payments.gateway_order_id VARCHAR(64) UNIQUE NULL.
    gateway_txn_ref holds the Razorpay payment id. Status values are the schema's
    (INITIATED, SUCCESS, FAILED, TIMEOUT, REFUNDED). PAYMENT_MODE = "razorpay" | "fake".

D9  Concurrency strategy. The active strategy and isolation level are read through
    concurrency.services.get_active_config(), backed by Redis key cc:config with a
    settings default (LOCK_STRATEGY="FINE_GRAINED", ISOLATION="READ_COMMITTED").
    Every booking-path service (hold, confirm, cancel, promote, expire) runs through
    concurrency.run_txn(txn_type, fn) which opens the transaction, sets isolation,
    SET LOCAL lock_timeout = '5s', sets rail.txn_id, writes transaction_log, retries.

D10 Real-time. Broadcasts are sent from services with transaction.on_commit(), via
    realtime.publish.seat_changed(...) and realtime.publish.user_event(...). The
    pg_notify trigger in the schema stays, but nothing depends on it.

D11 Coach identity. A coach in URLs is run_coaches.run_coach_id. A seat is seats.seat_id.

D12 API prefix /api/v1/. WebSocket prefix /ws/. OpenAPI at /api/schema/, docs at /api/docs/.

D13 Fares come from fare_rules: base_per_km x distance (at least min_distance_km) +
    reservation_fee + superfast_charge (SUPERFAST/RAJDHANI/SHATABDI/DURONTO/VANDE_BHARAT) +
    tatkal charge (quota TQ/PT: clamp(base x tatkal_pct/100, tatkal_min, tatkal_max)),
    then GST gst_pct. Round to 2 decimals, ROUND_HALF_UP. Implemented once in
    catalog.services.fare.quote_fare().

D14 Windows development. Local PostgreSQL is 18.3 on Windows x86_64 (EDB installer,
    service "postgresql-x64-18", port 5432); pgcrypto and btree_gist ship with it. Docker
    and CI use the Linux image postgres:18.3 so behaviour matches. Rules for local dev:
    - Load the schema with psql from "C:\Program Files\PostgreSQL\18\bin"; files are UTF-8,
      run psql with -v ON_ERROR_STOP=1 and set PGCLIENTENCODING=UTF8.
    - Use pathlib everywhere; never hard-code "/" paths. Line endings LF via .gitattributes.
    - Gunicorn does not run on Windows: dev server is `uvicorn config.asgi:application
      --reload`; Gunicorn+Uvicorn workers only in Docker/production.
    - Celery on Windows: `celery -A config worker --pool=solo` (or threads) in dev.
    - Redis: Docker Desktop (WSL2) or Memurai; REDIS_URL=redis://localhost:6379.
    - WeasyPrint needs the GTK/Pango runtime on Windows (MSYS2); document it, and make
      the PDF test skip with a clear message if the libraries are missing.
    - Provide tasks.ps1 with the same targets as the Makefile (make is optional on Windows).
    - Locust and the 100/200-thread concurrency tests: raise max_connections to 300 in
      postgresql.conf for local runs and document it.
```

## Block C – UI/UX Design System (paste with Module 14, and with any prompt that touches the UI)

The UI uses one calm, trustworthy visual language: deep indigo for brand and actions, a clear four-colour seat legend, and big readable type for a stressful task (booking under a countdown). Every colour pair below meets WCAG AA contrast.

```text
UI DESIGN SYSTEM – "RailSeat"

PRINCIPLES
1. Clarity under pressure: one primary action per screen; the hold countdown is always visible.
2. Never rely on colour alone: every seat status also has an icon/pattern and a text label.
3. Feedback in under 100 ms: optimistic UI, skeleton loaders, toast on every server result.
4. Mobile first: design at 360 px, then sm 640 / md 768 / lg 1024 / xl 1280.
5. Accessible: WCAG 2.2 AA, full keyboard use, visible focus ring, aria-live for live changes,
   prefers-reduced-motion respected.

TOKENS (put in tailwind.config.ts theme.extend and as CSS variables in src/styles/tokens.css;
support light and dark with class="dark" on <html>)
- brand:   primary #3730A3 (indigo-800), primary-hover #312E81, primary-soft #EEF2FF
- accent:  #F59E0B (amber-500) for Tatkal badges and highlights only
- neutral: bg #F8FAFC, surface #FFFFFF, border #E2E8F0, text #0F172A, text-muted #475569
- dark:    bg #0B1120, surface #111827, border #1F2937, text #F1F5F9, text-muted #94A3B8
- status:  success #15803D, warning #B45309, danger #B91C1C, info #1D4ED8
- SEAT LEGEND (fill / border / icon / label):
    AVAILABLE  #DCFCE7 / #16A34A / none            / "Available"
    SELECTED   #3730A3 / #312E81 / check, white    / "Selected"
    HELD       #FEF3C7 / #D97706 / clock           / "On hold"
    BOOKED     #E2E8F0 / #94A3B8 / diagonal stripes, x / "Booked"
    BLOCKED    #F1F5F9 / #CBD5E1 / lock            / "Not bookable"
    LADIES/SS quota seats get a small corner tag "L" / "SS".
- radius: sm 6px, md 10px, lg 16px, full 9999px
- shadow: card 0 1px 3px rgba(15,23,42,.08); popover 0 10px 30px rgba(15,23,42,.15)
- spacing: Tailwind 4-px scale; page padding 16px mobile, 32px desktop; max content width 1200px
- typography: "Inter" (UI) and "JetBrains Mono" (PNR, train numbers, timers), self-hosted via
  @fontsource. Scale: display 32/40 semibold, h1 24/32 semibold, h2 20/28 semibold,
  body 16/24 regular, small 14/20, caption 12/16. Numbers use tabular-nums.
- motion: 150 ms ease-out for hover/press, 250 ms for panels; seat status change animates a
  300 ms pulse ring; disabled when prefers-reduced-motion.

LAYOUT
- Passenger shell: sticky top bar (logo "RailSeat", search shortcut, My Bookings, PNR Status,
  avatar menu); on mobile a bottom tab bar (Search, Bookings, PNR, Account).
- Booking flow shows a 4-step progress stepper: 1 Select seats > 2 Passengers > 3 Pay > 4 Ticket.
- Admin shell: left sidebar (Runs & Seats, Strategy, Live Metrics, Alerts, Deadlocks,
  Invariants), collapsible to icons; top bar shows environment badge (DEV/PROD) and live
  connection dot (green connected, amber reconnecting, red offline).

COMPONENT LIBRARY (src/components/ui, each with a Vitest test and typed props)
Button (primary, secondary, ghost, danger; sizes sm/md/lg; loading spinner; min height 44px),
Input, Select, Combobox (station autocomplete with code + name, keyboard navigable),
DatePicker (native date input styled, min=today, max=today+60),
Card, Badge (CNF green, RAC amber, WL red, CAN grey, TATKAL amber outline), Tabs, Dialog
(focus trap, Esc closes), Drawer (mobile filters), Toast (sonner), Skeleton, EmptyState
(icon + title + one-line help + action), ErrorState (with Retry), Stepper, CountdownTimer,
SeatLegend, Berth (single seat button), Table (sortable, sticky header), StatCard, LiveDot.

KEY UX RULES
- Search form: From / swap button / To / Date / Class / Quota on one row (desktop), stacked on
  mobile. Remember the last search in localStorage (wrapped in try/catch).
- Result card: train no. + name, departure > duration > arrival with station codes, running
  days as 7 small pills, then one chip per class showing fare and status
  ("AVL 42" green, "RAC 5" amber, "WL 23" red), each chip clickable to the seat map.
- Seat map: coach tabs (S1, S2, B1...) with available count; coach drawn as compartments of 8
  (LB MB UB x2 + SL SU) using CSS grid; each berth is a <button> with aria-label like
  "Coach S1 berth 23, lower berth, available" and aria-pressed when selected; arrow keys move
  between berths. Sticky bottom bar on mobile: selected berths, fare total, "Hold seats" button.
- Hold countdown: shown in the stepper bar from hold creation; turns amber at 2:00 and red at
  0:59; at 1:00 a toast warns "1 minute left to pay"; at 0:00 a modal says the hold expired and
  offers "Search again".
- Conflicts: when another user takes a seat, that berth flips to HELD/BOOKED with a pulse and a
  toast "Berth 23 was just taken by another passenger", and it is removed from the selection.
- Forms: inline validation on blur, error text under the field in danger colour with an icon,
  submit disabled only while submitting.
- E-ticket: printable layout (@media print) with PNR in large mono, QR code of the PNR,
  passenger table, coach/berth, fare breakup, and "Download PDF" button.
- Empty, loading and error states exist for every list and page.
```

## Module 1 – Project Scaffolding & Configuration

Goal: a repository that boots with `make up` and where every later module plugs in without touching settings again.

```text
[Paste Block A + Block B]

TASK: Implement Module 1 – Project Scaffolding & Configuration.

1. Repository layout (monorepo):
   railway/
     backend/  (Django project "railway": config/ package + apps/ package)
       config/settings/{__init__,base,dev,prod,test}.py, config/{urls,asgi,wsgi,celery}.py
       apps/{core,accounts,catalog,inventory,booking,waitlist,payments,realtime,
             concurrency,monitoring}/  each with apps.py, __init__.py, urls.py, services.py,
             tests/__init__.py (empty urls.py returns urlpatterns = [])
       db/railway_reservation_schema_pg.sql   (I will paste it; copy verbatim)
       manage.py, pyproject.toml, Makefile, .env.example, README.md
     frontend/ (created in Module 14; add only a placeholder README now)
     infra/    (created in Module 16; placeholder README)
2. Settings (django-environ, read .env):
   - base.py: INSTALLED_APPS incl. daphne-free setup (channels), rest_framework,
     rest_framework_simplejwt.token_blacklist, drf_spectacular, django_filters,
     corsheaders, django_celery_beat, django_prometheus, all 10 apps with label = app name.
   - DATABASES default: ENGINE postgresql, OPTIONS {"options": "-c search_path=rail,public"},
     CONN_MAX_AGE=60, CONN_HEALTH_CHECKS=True, ATOMIC_REQUESTS=False.
   - AUTH_USER_MODEL = "accounts.User" (model comes in Module 3; create a minimal
     accounts/models.py stub now so migrations resolve – the full model replaces it later
     with the same class name and table).
   - CACHES: django_redis, REDIS_URL db 0; Celery broker REDIS_URL db 1; Channels layer db 2.
   - REST_FRAMEWORK: JWTAuthentication, IsAuthenticated default, PageNumberPagination
     PAGE_SIZE 20, DjangoFilterBackend, drf-spectacular AutoSchema,
     EXCEPTION_HANDLER "apps.core.exceptions.api_exception_handler" (produces the error shape
     from Block A), throttle rates: anon 60/min, user 300/min, login 10/min, pnr 30/min.
   - SIMPLE_JWT: access 15 min, refresh 7 days, ROTATE_REFRESH_TOKENS + BLACKLIST_AFTER_ROTATION.
   - Custom settings: HOLD_TTL_SECONDS=600, LOCK_STRATEGY, ISOLATION, PAYMENT_MODE,
     RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET, FRONTEND_URL.
   - TIME_ZONE="Asia/Kolkata", USE_TZ=True. JSON structured logging (python-json-logger).
   - dev.py: DEBUG, silk, CORS for http://localhost:5173. test.py: fast password hasher,
     CELERY_TASK_ALWAYS_EAGER, in-memory channel layer, locmem cache only where Redis not
     needed (keep Redis for hold tests via REDIS_URL). prod.py: security headers, secure cookies.
3. config/asgi.py: ProtocolTypeRouter {http: django app, websocket: AllowedHostsOriginValidator
   (JwtAuthMiddleware(URLRouter(realtime.routing.websocket_urlpatterns)))}; create
   realtime/routing.py with an empty list and realtime/middleware.py stub now.
4. config/celery.py with autodiscover; config/urls.py mounting /api/v1/<app>/ includes,
   /api/schema/, /api/docs/ (Swagger), /admin/, /metrics (django_prometheus), /healthz
   (returns {"db": "ok", "redis": "ok"} after real checks).
5. core app: exceptions.py (DomainError base with code/http_status; SeatTaken 409,
   HoldExpired 410, NotFound 404, ValidationFailed 422, Conflict 409), enums.py (all
   TextChoices from D3), fields.py (PgEnumField), and the migration 0001_rail_schema that
   reads db/railway_reservation_schema_pg.sql, strips lines 1-to-"\connect" and the
   CREATE SCHEMA line is changed to CREATE SCHEMA IF NOT EXISTS rail, then RunSQL with a
   reverse of DROP SCHEMA rail CASCADE. Also 0002 (users.last_login) and 0003
   (payments.gateway_order_id) from Block B.
6. pyproject.toml with pinned versions, requires-python ">=3.14", ruff (line 100, isort,
   target-version "py314"), black (target-version py314), mypy (python_version = "3.14")
   + django-stubs + djangorestframework-stubs, pytest config (DJANGO_SETTINGS_MODULE=config.settings.test).
7. Makefile: install, up, down, migrate, seed, run, worker, beat, test, cov, lint, fmt,
   schema (export OpenAPI to frontend/openapi.json), load.
8. README "Local setup": prerequisites, copy .env.example .env, PostgreSQL 18.3 for Windows
   running natively (see D14), Redis via Docker or Memurai, migrate, seed, run (give both
   the PowerShell commands and the make equivalents).

DONE WHEN:
- `python manage.py check` and `migrate` succeed on an empty PostgreSQL 18.3 and \dn shows rail.
- GET /healthz returns 200 with db and redis ok; /api/docs/ renders.
- `make lint` and `make test` pass (include a test for /healthz and the error handler shape).
```

## Module 2 – Database Models, Admin & Seed Data

Goal: every rail table available as a typed Django model, visible in the admin, plus realistic demo data.

```text
[Paste Block A + Block B]

TASK: Implement Module 2 – Models, Admin & Seed Data.

1. Write unmanaged models (D1, D2, D3) for EVERY table in the SQL file, column-for-column,
   same names, same nullability, ForeignKey with db_column and on_delete=DO_NOTHING
   (the DB enforces cascades). Place them:
   - accounts: Role, User (stub kept compatible; full auth logic in Module 3), UserSession
   - catalog: Station, Train, TrainRoute, TrainRunningDay, TravelClass, Quota, CoachType,
              BerthLayout, TrainCoachComposition, FareRule
   - inventory: TrainRun, RouteSegment, RunCoach, Seat, SeatSegmentInventory,
                ClassAvailability
   - booking: BookingRequest, SeatHold, SeatHoldItem, Booking, BookingPassenger
   - waitlist: WaitlistQueue, Cancellation, PromotionHistory
   - payments: Payment, Refund
   - concurrency: TransactionLog, LockEvent, DeadlockEvent, AuditLog
   - monitoring: InvariantViolation, Alert, MetricsSnapshot, LoadTestRun
   Also unmanaged read-only models for views: VSeatAvailability, VPnrStatus,
   VInvariantCheck (no primary key in DB: use a CompositePrimaryKey of the natural columns).
   Generated/identity columns: use AutoField/BigAutoField with db_default handled by DB;
   transaction_log.latency_ms and pg_xid are read-only (exclude from inserts via
   db_returning / GeneratedField).
2. Create one Django migration per app with the models as managed=False (state only) so
   relations resolve; no DDL is emitted for rail tables.
3. Model helpers: __str__ on every model; Seat.label -> "S1/23/LB"; TrainRun.segment_range
   (from_station, to_station) -> (from_seq, to_seq) raising ValidationFailed if the train
   does not stop there or order is wrong.
4. Admin: register every model with list_display, list_filter on enum/status/date fields,
   search_fields (station_code, train_no, pnr, email), raw_id_fields for big FKs,
   read-only admin for logs and views. Seat-segment inventory admin is read-only.
5. Management command seed_demo (idempotent, wrapped in transaction.atomic):
   - Uses reference rows already inserted by the SQL file (roles, classes, quotas, coach types,
     6 Karnataka stations, train 16589 and its route).
   - Adds stations MAJN (Mangaluru Jn), MYS (Mysuru Jn), NDLS (New Delhi) and 2 more trains:
     12627 Karnataka Express (SBC>NDLS via UBL, SUPERFAST) and 16585 Mangaluru Express (SBC>MAJN).
   - Berth layouts: SL 72 (8 per compartment: LB MB UB LB MB UB SL SU; SL berths is_rac_berth),
     3A 64 (same pattern, 8 compartments), 2A 46 (LB UB LB UB SL SU), using a function
     generate_berth_layout(coach_type) in catalog/services.py.
   - Composition per train: S1-S4 (SL), B1-B2 (3A), A1 (2A).
   - Fare rules for each train_type x class x GN/TQ valid from 2026-01-01.
   - Users: admin@rail.test / Admin@123 (ADMIN), ops@rail.test (OPS), clerk@rail.test (CLERK),
     3 passengers p1..p3@rail.test / Pass@123.
   - Two runs per train (today+7 and today+8) created by calling
     inventory.services.create_run() (Module 5 implements opening; here create_run inserts
     train_runs, route_segments, run_coaches, seats, class_availability and leaves
     run_status SCHEDULED). Print a summary table at the end.

DONE WHEN:
- `python manage.py seed_demo` runs twice with no errors and no duplicate rows.
- Admin lists all models; searching a train number works.
- Tests: model round-trip for an enum field (saves SEAT "HELD" and reads it back),
  segment_range validation, seed idempotency, berth layout counts (SL=72, 3A=64, 2A=46).
```

## Module 3 – Authentication & Roles

Goal: JWT login for passengers, clerks, ops and admins, with role-based permissions and rate limiting.

```text
[Paste Block A + Block B]

TASK: Implement Module 3 – Authentication & Roles.

1. accounts.User (full version, decision D5): fields from rail.users + last_login;
   UserManager.create_user(email, password, full_name, mobile, gender, role_code="PASSENGER")
   which also derives a unique username from the email; create_superuser -> ADMIN.
   Properties: role_code, is_staff, is_admin, is_ops, is_clerk.
2. Endpoints under /api/v1/auth/:
   POST register      {email, password, full_name, mobile, gender, date_of_birth?,
                       id_proof_type?, id_proof_no?} -> 201 {user, access, refresh}
   POST login         {email, password} -> {access, refresh, user}  (custom TokenObtainPair
                       adding role and full_name claims)
   POST refresh       {refresh} -> {access, refresh}
   POST logout        {refresh} -> 205, blacklists the token
   GET/PATCH me       profile (email and role not editable)
   POST change-password {old_password, new_password}
   Each login also inserts a rail.user_sessions row (ip, user agent, expires_at).
3. Validation: mobile ^[6-9][0-9]{9}$; password >= 8 with letter + digit (Django validators);
   email unique case-insensitive; id_proof_no format per type (AADHAAR 12 digits,
   PAN [A-Z]{5}[0-9]{4}[A-Z], PASSPORT [A-Z][0-9]{7}), then stored masked.
4. Permissions in accounts/permissions.py: IsPassenger, IsClerk, IsAdmin, IsOps
   (OPS or ADMIN), IsOwnerOrStaff (obj.user_id == request.user.pk or staff).
5. Throttles: LoginRateThrottle (10/min per IP+email, Redis cache), RegisterThrottle 5/min.
6. OpenAPI: extend_schema with request/response examples for each endpoint.
7. Tests: register success + duplicate email 400, login success/fail, throttled 11th login
   returns 429 with error code THROTTLED, refresh rotation, logout blacklists (refresh again
   -> 401), me returns masked id proof, permission classes per role.

DONE WHEN: all tests pass; Swagger "Authorize" with a token works on /auth/me.
```

## Module 4 – Train Catalogue, Search & Fare

Goal: passengers find trains between two stations on a date and see segment-correct availability and fares.

```text
[Paste Block A + Block B]

TASK: Implement Module 4 – Train Catalogue, Search & Fare (app: catalog).

1. Endpoints (AllowAny, anon throttle):
   GET /api/v1/catalog/stations?q=ban        -> [{code, name, city, state}] max 10, matches
        code prefix or name/city icontains, ordered exact-code first.
   GET /api/v1/catalog/trains/search?from=SBC&to=UBL&date=2026-12-01&class=SL&quota=GN
        -> paginated list of {run_id, train_no, train_name, train_type, from:{code, seq,
           departure, day_offset}, to:{code, seq, arrival, day_offset}, duration_minutes,
           distance_km, running_days[1..7], classes:[{class_code, fare,
           availability:{status: "AVAILABLE"|"RAC"|"WL"|"REGRET", available, rac, wl}}]}
        class and quota optional (default all classes, GN).
   GET /api/v1/catalog/runs/{run_id}/availability?from=SBC&to=UBL&class=SL&quota=GN
   GET /api/v1/catalog/trains/{train_no}         -> train + full route
   GET /api/v1/catalog/fare?run_id=&from=&to=&class=&quota=&age=  -> fare breakup
2. Search query (catalog/services/search.py): one SQL query joining train_routes twice
   (r1.station_code=from, r2.station_code=to, r1.stop_seq < r2.stop_seq) with train_runs on
   journey_date adjusted by r1.day_offset (a train leaving origin on D-1 that reaches "from"
   on D must be found), run_status in (OPEN), train active. Use select_related /
   prefetch_related; assert in tests with django_assert_max_num_queries(6).
3. Availability (catalog/services/availability.py, function get_availability(run_id,
   class_code, quota_code, from_seq, to_seq)):
   available = count of seats where for ALL segment_no in [from_seq, to_seq) status =
   AVAILABLE (GROUP BY seat_id HAVING bool_and(status='AVAILABLE') AND count(*) = to-from).
   rac = class_availability.rac_capacity - active RAC queue rows for the run/class/quota.
   wl  = active WL rows. Status: available>0 -> AVAILABLE; else rac>0 -> RAC; else
   wl < wl_limit -> WL; else REGRET.
4. Cache: Redis key avail:{run}:{class}:{quota}:{from}:{to}, TTL 30 s. Invalidate with
   catalog.services.availability.invalidate(run_id, class_code) which deletes the pattern
   avail:{run}:{class}:* using django-redis delete_pattern. Later modules call it inside
   transaction.on_commit after every hold, booking, cancel, expiry and promotion.
5. Fare: quote_fare() per decision D13, returns {base, reservation_fee, superfast_charge,
   tatkal_charge, gst, total}; children 5-11 pay full fare (keep simple, document it).
6. Tests (with factories): overlap rule – seat booked A>C on route A-B-C-D makes it
   unavailable for B>D but available for C>D; day_offset search; cache hit then invalidation;
   fare arithmetic for SL GN, 3A TQ with clamp; stations autocomplete ordering.

DONE WHEN: search for SBC>UBL on a seeded date returns train 16589 with SL availability 288
(4 coaches x 72) and the tests pass.
```

## Module 5 – Seat Inventory & Seat Map

Goal: open runs for booking and show a coach layout with each berth's live status for a chosen journey.

```text
[Paste Block A + Block B]

TASK: Implement Module 5 – Seat Inventory & Seat Map (app: inventory).

1. inventory/services.py:
   - create_run(train_no, journey_date) (used by seed in Module 2; make it complete here).
   - open_run(run_id): only from SCHEDULED; inside one transaction inserts one
     seat_segment_inventory row per (seat, segment) with class_code from the coach type and
     quota_code from the seat, using a single INSERT ... SELECT (no Python loops);
     sets run_status OPEN. Idempotent (ON CONFLICT DO NOTHING).
   - get_seat_map(run_id, run_coach_id, from_seq, to_seq) -> coach info + list of berths with
     {seat_id, berth_no, berth_type, compartment_no, quota_code, status, hold_expires_at,
     is_mine}. Status for the journey = BOOKED if any segment BOOKED, else HELD if any HELD,
     else BLOCKED if any BLOCKED, else AVAILABLE (one aggregated SQL query).
   - block_seats(run_id, seat_ids, from_seq?, to_seq?, reason, actor) and unblock_seats(...):
     lock rows FOR UPDATE ordered by (seat_id, segment_no); only AVAILABLE -> BLOCKED and
     BLOCKED -> AVAILABLE allowed (others raise Conflict); write audit_log rows with
     action BLOCK/UNBLOCK and the reason; invalidate availability cache on commit.
2. Endpoints:
   GET  /api/v1/inventory/runs/{run_id}/coaches?class=SL -> [{run_coach_id, coach_label,
        class_code, available_count}] for the journey (from/to query params).
   GET  /api/v1/inventory/runs/{run_id}/coaches/{run_coach_id}/seatmap?from=SBC&to=UBL
   POST /api/v1/inventory/admin/runs/{run_id}/open           (IsAdmin)
   POST /api/v1/inventory/admin/runs/{run_id}/seats/block    (IsAdmin) {seat_ids, reason}
   POST /api/v1/inventory/admin/runs/{run_id}/seats/unblock  (IsAdmin)
   GET  /api/v1/inventory/admin/runs?status=&date=           (IsAdmin, paginated)
3. Management command open_runs --days-ahead 60: opens every SCHEDULED run whose
   booking_opens_at <= now() (Celery calls it in Module 11).
4. Tests: open_run row count = seats x segments; seat map statuses for partial overlaps;
   block then hold attempt fails; unblock audit row exists; non-admin gets 403.

DONE WHEN: seat map for coach S1 returns 72 berths with correct berth types and the
aggregated status, using at most 3 queries.
```

## Module 6 – Seat Hold (Temporary Reservation, Redis + PostgreSQL)

Goal: a passenger can hold chosen or auto-allocated berths for 10 minutes; two people can never hold the same berth.

```text
[Paste Block A + Block B]

TASK: Implement Module 6 – Seat Hold (app: booking, services in booking/services/hold.py).

1. POST /api/v1/booking/holds  (IsAuthenticated; header Idempotency-Key optional UUID)
   body: {run_id, from_station, to_station, class_code, quota_code,
          seat_ids?: [int], auto_allocate?: bool,
          passengers: [{name, age, gender, berth_preference, concession_code?}] (1-6)}
   rules: exactly one of seat_ids / auto_allocate=true; len(seat_ids) == len(passengers);
   TQ/PT quota only after quota opens (quotas.opens_days_before + opens_at_time);
   run must be OPEN and not CHARTED.
   201 -> {hold_id, expires_at, seats:[{seat_id, label, berth_type}], fare_quote,
           passengers}. Store passengers in Redis key hold:{id}:pax (JSON, same TTL) for
           Module 8.
2. Algorithm create_hold(...), executed through concurrency.run_txn("HOLD", ...) (D9; until
   Module 7 exists, write a minimal run_txn in concurrency/services.py with READ COMMITTED,
   lock_timeout 5s and transaction_log insert, which Module 7 will extend):
   a. Fast reject: for each seat, Redis SET seatlock:{run}:{seat}:{from}:{to} <token> NX
      EX HOLD_TTL_SECONDS. If any fails, delete keys already set and raise SeatTaken
      (409, code SEAT_TAKEN, details.seat_ids). Redis is only a pre-filter: PostgreSQL
      remains the source of truth.
   b. Insert booking_requests (request_uuid = Idempotency-Key or uuid4). If the key already
      exists for this user, return the existing hold (200) instead of creating a new one.
   c. SELECT ... FROM seat_segment_inventory WHERE run_id AND seat_id = ANY(:ids) AND
      segment_no >= from AND segment_no < to ORDER BY seat_id, segment_no FOR UPDATE
      (Django: select_for_update(), order_by("seat_id", "segment_no")).
   d. Verify every row AVAILABLE and the class/quota match; else raise SeatTaken.
   e. Insert seat_holds (expires_at = now + TTL), seat_hold_items, UPDATE rows to HELD with
      hold_id and version = version + 1.
   f. on_commit: invalidate availability cache, realtime.publish.seat_changed for each seat
      (stub publish functions now if Module 12 not done), log metric.
   g. On any exception: roll back, delete the Redis seat keys, write transaction_log ABORTED
      with abort_reason (NO_SEATS, LOCK_TIMEOUT, DEADLOCK_VICTIM, ERROR).
3. Auto-allocation (auto_allocate=true): in one transaction select candidate seats with
   FOR UPDATE SKIP LOCKED where the seat is fully AVAILABLE on the range, then choose with
   this priority: (1) honour each passenger's berth_preference, (2) keep the whole group in
   one coach and the fewest compartments, (3) lowest coach position then berth_no.
   Senior citizens (age >= 60) and passengers in SS quota prefer LB. If not enough seats ->
   raise NoSeatsAvailable (409, code NO_SEATS, details include RAC/WL availability) so the UI
   can offer a waitlisted booking in Module 8.
4. DELETE /api/v1/booking/holds/{hold_id}: owner only; ACTIVE -> RELEASED, seats back to
   AVAILABLE (only rows still HELD by this hold), Redis keys deleted, broadcast.
   GET /api/v1/booking/holds/{hold_id}: status + seconds_left.
5. Limits: max 1 ACTIVE hold per user per run; max 6 passengers.
6. Tests (pytest.mark.django_db(transaction=True)): happy path; second user on same seat
   gets 409; overlapping segment conflict; idempotent replay returns same hold_id;
   release frees seats; 20 threads holding the same seat -> exactly 1 success;
   auto-allocate keeps a group of 4 in one compartment when possible.

DONE WHEN: all tests pass and transaction_log has one COMMITTED HOLD row per success and
one ABORTED row per failure.
```

## Module 7 – Concurrency Control Engine

Goal: four switchable locking strategies with retries, deadlock detection and full lock logging, so the project can prove and compare correctness.

```text
[Paste Block A + Block B]

TASK: Implement Module 7 – Concurrency Control Engine (app: concurrency).
Replace the minimal run_txn from Module 6 with the full version below. Keep its signature.

1. concurrency/config.py: get_active_config() -> CcConfig(strategy: LockStrategy,
   isolation: Isolation); set_active_config(...) writes Redis cc:config and an audit_log row.
2. concurrency/txn.py: run_txn(txn_type: TxnType, fn: Callable[[TxnContext], T],
   *, request_id: int | None = None, max_retries: int = 3) -> T
   - generates txn_id (uuid4); for attempt in 0..max_retries:
       with transaction.atomic(): SET TRANSACTION ISOLATION LEVEL <level> (first statement),
       SET LOCAL lock_timeout = '5s', SELECT set_config('rail.txn_id', txn_id, true),
       call fn(ctx) where ctx carries txn_id, strategy, isolation, attempt.
   - transaction_log: insert BEGIN row in an AUTONOMOUS way (separate connection alias
     "log" pointing at the same DB, so the row survives rollback), update to COMMITTED or
     ABORTED with abort_reason and retry_no, set ended_at.
   - Retry on psycopg errors SerializationFailure (40001) -> SERIALIZATION_FAILURE,
     DeadlockDetected (40P01) -> DEADLOCK_VICTIM (also insert deadlock_events with
     detected_by POSTGRES, parsing the PIDs from the error detail), LockNotAvailable /
     QueryCanceled due to lock_timeout (55P03/57014) -> LOCK_TIMEOUT, VersionConflict ->
     VERSION_CONFLICT. Backoff: sleep(min(0.05 * 2**attempt, 0.5) * random.uniform(0.5, 1.5)).
     Domain errors (SeatTaken, NoSeatsAvailable, HoldExpired) are NOT retried.
   - Add the "log" database alias in settings (same params, AUTOCOMMIT).
3. concurrency/strategies.py: abstract class LockStrategyBase with
   lock_segments(ctx, run_id, seat_ids, from_seq, to_seq) -> list[SegmentRow] and
   apply_update(ctx, rows, new_status, hold_id=None, passenger_id=None) -> None.
   Implementations, registered in STRATEGIES dict keyed by LockStrategy:
   - GlobalLock: SELECT pg_advisory_xact_lock(hashtext('run:' || run_id)) then plain reads.
   - FineGrained: select_for_update() on just the requested rows, ordered (seat_id, segment_no).
   - Pessimistic2PL: growing phase locks ALL rows of the range for the class/quota (like
     fn_hold_seats_pessimistic) in sorted order, no lock released before commit; records
     the phase in lock_events.
   - Optimistic: plain SELECT with version, then UPDATE ... SET status, version=version+1
     WHERE seat_id=? AND segment_no=? AND version=? AND status=<expected>; if any rowcount
     == 0 raise VersionConflict (the txn retries).
   Booking services (hold, confirm, cancel, promote, expire) MUST call
   STRATEGIES[ctx.strategy] instead of locking directly. Refactor Module 6 accordingly.
4. Lock events: concurrency/locklog.py records REQUEST, GRANTED (with wait_ms), RELEASED
   (on commit hook), TIMEOUT, ABORTED into lock_events via the "log" alias, batched with
   executemany at the end of each attempt to keep the hot path fast. resource_key format
   "seat:{seat_id}:seg:{segment_no}" or "run:{run_id}".
5. Application wait-for graph (concurrency/waitfor.py) for app-level locks used by the
   GLOBAL strategy and the promotion worker: in-Redis graph (hash wfg:edges txn->txn,
   set of holders per resource). On each wait, add edge and run DFS cycle detection; on a
   cycle choose the victim = youngest txn (latest start), raise DeadlockVictim in that txn,
   insert deadlock_events (APP_WAIT_FOR_GRAPH, cycle_txns, cycle_resources, victim_retried).
6. Admin API: GET/PUT /api/v1/concurrency/config (IsAdmin) {strategy, isolation};
   GET /api/v1/concurrency/lock-events?txn_id=&since= ; GET /api/v1/concurrency/deadlocks;
   GET /api/v1/concurrency/live-waits (reads view v_live_lock_waits).
7. Tests (transaction=True, real PostgreSQL): for EACH of the 4 strategies x 3 isolation
   levels, 100 threads (ThreadPoolExecutor, each thread closes its DB connection at the end)
   try to hold the same seat-segment: assert exactly 1 success, 99 clean domain errors,
   no unhandled exception, invariant query v_invariant_check returns 0 rows. Also: optimistic
   retry path counted in transaction_log.retry_no; forced deadlock between two txns locking
   seats in opposite order (bypassing sorted order in a test-only helper) produces one
   deadlock_events row and a retried success; wait-for graph unit test on a 3-cycle.

DONE WHEN: the 12-combination concurrency test passes three runs in a row.
```

## Module 8 – Booking Confirmation & PNR

Goal: turn a paid hold into a confirmed booking with a PNR, or into an RAC/waitlisted booking when no berth is free, and send the e-ticket.

```text
[Paste Block A + Block B]

TASK: Implement Module 8 – Booking & PNR (app: booking, booking/services/confirm.py).

1. confirm_booking(hold_id: int, payment_id: int) -> Booking, via run_txn("BOOK"):
   a. SELECT seat_holds FOR UPDATE; must be ACTIVE and expires_at > now(), else raise
      HoldExpired (Module 10 handles refund).
   b. If a booking already exists for this hold_id, return it (idempotent).
   c. Lock the hold's seat segments through the active strategy; verify status HELD and
      hold_id matches.
   d. Insert bookings (pnr from DB default; boarding_code = from station; pax_count;
      total_fare from the payment; channel; booking_status CONFIRMED), then
      booking_passengers (pax_seq 1..n, booking_status = current_status = CNF, seat_id,
      fare per passenger) using passengers stored in Redis hold:{id}:pax.
   e. UPDATE segments to BOOKED with passenger_id, hold_id NULL, version + 1.
   f. seat_holds -> CONVERTED, closed_at; payments.pnr set; booking_requests -> DONE.
   g. on_commit: invalidate cache, broadcast seat changes and user event BOOKING_CONFIRMED,
      queue Celery send_ticket_email and send_sms.
2. Waitlisted booking: create_waitlisted_booking(user, run_id, from, to, class, quota,
   passengers, payment_id) for when the hold step returned NO_SEATS and the user chose to
   book anyway. Under the active strategy, lock class_availability row FOR UPDATE, then for
   each passenger: if RAC capacity left -> RAC with position next_rac_no (increment),
   assign a shared RAC berth (side-lower, is_rac_berth, 2 passengers per berth) and set
   those segments BOOKED for the first RAC passenger only; else WL with next_wl_no up to
   wl_limit, else raise NoSeatsAvailable (REGRET). Insert waitlist_queue rows.
   booking_status = RAC if any RAC and no WL, WAITLISTED if any WL, CONFIRMED otherwise.
   (Keep the RAC rule documented in one docstring so Module 9 promotes consistently.)
3. Endpoints:
   GET /api/v1/booking/bookings              mine, paginated, filter status, upcoming/past
   GET /api/v1/booking/bookings/{pnr}        IsOwnerOrStaff, full detail + passengers
   GET /api/v1/booking/bookings/{pnr}/ticket.pdf   e-ticket PDF
   GET /api/v1/booking/pnr-status/{pnr}      AllowAny, throttle pnr 30/min, reads view
       v_pnr_status, masks passenger names (first letter + ***) for anonymous callers.
4. E-ticket: WeasyPrint HTML template booking/templates/ticket.html following Block C
   (PNR in mono, QR code via segno, train, journey, passenger table, fare breakup,
   important notes). Cache the PDF bytes in Redis 1 hour keyed by pnr + booking.version.
5. Celery tasks (notifications queue) send_ticket_email(pnr) using Django email backend
   (console in dev) with the PDF attached; send_sms(pnr) logs to console in dev via an
   SmsGateway interface.
6. Tests: confirm happy path; confirm after expiry raises HoldExpired and no rows change;
   double confirm returns same PNR; waitlist positions are sequential under 50 parallel
   waitlisted bookings (no duplicate positions, unique constraint never violated);
   pnr-status masking; PDF endpoint returns application/pdf.

DONE WHEN: a full hold -> fake payment -> confirm run produces a 10-digit PNR, BOOKED
segments, and an email in the console with the PDF.
```

## Module 9 – Cancellation, RAC & Waitlist Promotion, Charting

Goal: cancel whole or partial bookings fairly, refund correctly, and promote RAC/WL passengers strictly in order.

```text
[Paste Block A + Block B]

TASK: Implement Module 9 – Cancellation & Promotion (app: waitlist).

1. POST /api/v1/booking/bookings/{pnr}/cancel {passenger_ids?: [int], reason?}
   (IsOwnerOrStaff; all passengers when omitted). cancel_passengers() via run_txn("CANCEL"):
   lock booking (FOR UPDATE), lock each passenger's segments through the strategy, set
   segments AVAILABLE (passenger_id NULL) for CNF passengers, delete waitlist_queue rows
   for RAC/WL passengers (do NOT renumber the remaining positions; promotion
   simply uses ORDER BY queue_position). Insert cancellations (status_before, freed_seat_id),
   set current_status CAN, booking.booking_status = CANCELLED or PARTIALLY_CANCELLED,
   version + 1. Not allowed after run CHARTED/DEPARTED (409 CHART_PREPARED).
2. Refund rules (waitlist/services/refund.py, pure function, fully unit-tested):
   flat charge per passenger: 1A/EC 240, 2A 200, 3A/CC/3E 180, SL 120, 2S 60 (rupees);
   > 48 h before departure: fare - flat charge; 48-12 h: 25% of fare (min flat charge);
   12-4 h: 50% of fare (min flat charge); < 4 h: no refund; WL/RAC cancelled: fare - 60;
   TQ/PT confirmed: no refund; CHART_DROPPED: full fare. Insert refunds PENDING and queue
   payments.tasks.process_refund(refund_id) on commit.
3. Promotion (waitlist/services/promote.py) promote_after_release(run_id, class_code,
   quota_code, cancellation_id), Celery task on the critical queue, via run_txn("PROMOTE"):
   loop: find a free seat for the head of the queue's journey range; take the head row with
   SELECT ... FROM waitlist_queue WHERE run/class/quota AND queue_type='RAC'
   ORDER BY queue_position FOR UPDATE SKIP LOCKED LIMIT 1;
   RAC -> CNF (assign a fully free berth for its range, segments BOOKED, release its RAC
   share), then WL head -> RAC (take the freed RAC share). Strictly FIFO: a later passenger
   is never promoted before an earlier one whose range also fits; if the head does not fit
   the freed range, try the next only if it does not overtake a fitting earlier one
   (document the rule). Update current_status/current_position, insert promotion_history,
   update booking_status, recompute booking-level status. Stop when nothing fits.
   on_commit: broadcast seats, user event WAITLIST_PROMOTED to each promoted user, queue email.
4. Charting: management command + task prepare_chart(run_id): allowed 4 h before departure;
   locks the run; run_status CHARTED, chart_prepared(_at); all remaining WL passengers ->
   CAN with booking_status CHART_DROPPED, refunds at full fare; RAC stays RAC.
5. Tests: full and partial cancel; refund table-driven tests for every time band and class;
   promotion order with 10 RAC + 20 WL and 3 cancellations; two promotion workers running
   in parallel never promote the same passenger (assert promotion_history unique by
   passenger); chart drops WL and creates refunds; cancel after chart -> 409.

DONE WHEN: after cancelling one CNF berth, RAC 1 becomes CNF and WL 1 becomes RAC within
one promotion run, with both users notified.
```

## Module 10 – Payments (Razorpay Test Mode + Fake Mode)

Goal: pay for an active hold, confirm through a verified webhook, and refund safely when payment arrives too late.

```text
[Paste Block A + Block B]

TASK: Implement Module 10 – Payments (app: payments).

1. payments/gateway.py: Protocol PaymentGateway with create_order(amount_paise, receipt,
   notes) -> order_id, verify_signature(order_id, payment_id, signature) -> bool,
   verify_webhook(body: bytes, signature: str) -> bool, refund(payment_id, amount_paise) ->
   refund_ref. Implementations RazorpayGateway (official SDK, test keys) and FakeGateway
   (deterministic ids "fake_order_<n>", optional failure rate FAKE_PAYMENT_FAIL_PCT and
   delay FAKE_PAYMENT_DELAY_MS for Locust). Selected by PAYMENT_MODE.
2. POST /api/v1/payments/order {hold_id, method}: owner, hold ACTIVE with >= 30 s left;
   amount = fare quote total for all passengers; create gateway order; insert payments
   (INITIATED, amount rupees, gateway_order_id, method). Reuse an existing INITIATED payment
   for the same hold. Response {payment_id, order_id, amount_paise, currency "INR", key_id,
   prefill {name, email, contact}}.
3. POST /api/v1/payments/verify {payment_id, razorpay_order_id, razorpay_payment_id,
   razorpay_signature}: verify HMAC; then call handle_captured() (same function as webhook).
4. POST /api/v1/payments/webhook (AllowAny, CSRF exempt, raw body): verify
   X-Razorpay-Signature with RAZORPAY_WEBHOOK_SECRET (constant-time compare), 400 if invalid.
   Events: payment.captured -> handle_captured; payment.failed -> handle_failed.
   Idempotency: gateway_txn_ref UNIQUE; store processed event ids in Redis
   rzp:evt:{id} (7 days); a repeat returns 200 with no side effects.
5. handle_captured(payment, gateway_payment_id): lock payments row FOR UPDATE; if already
   SUCCESS return booking; set SUCCESS, gateway_txn_ref, completed_at; call
   booking.confirm_booking(hold_id, payment_id). If HoldExpired: mark payment SUCCESS then
   create a refund (full amount, cancellation_id NULL is not allowed by schema -> create
   the refund through a dedicated "late payment" path: migration core/0004 makes
   refunds.cancellation_id NULLABLE and adds refunds.reason VARCHAR(40)), status REFUNDED
   after the gateway refund succeeds, log transaction_log ABORTED with HOLD_EXPIRED, and
   send user event PAYMENT_REFUNDED.
6. handle_failed: payment FAILED, release the hold (Module 6 release service), abort_reason
   PAYMENT_FAILED, user event PAYMENT_FAILED.
7. FAKE mode endpoint POST /api/v1/payments/fake/complete {payment_id, outcome:
   "success"|"fail"} (only when PAYMENT_MODE=fake) which calls the same handlers.
8. payments.tasks.process_refund(refund_id): retries 5 times with backoff; PROCESSED or
   FAILED + alert.
9. Tests: order creation amount in paise; webhook bad signature 400; duplicate webhook
   idempotent; payment after expiry -> refund created and seats untouched; failure releases
   hold; fake mode full flow.

DONE WHEN: with PAYMENT_MODE=fake, hold -> order -> fake/complete success returns a
CONFIRMED booking, and a webhook replay changes nothing.
```

## Module 11 – Background Jobs (Celery + Beat)

Goal: all housekeeping runs automatically and safely alongside live traffic.

```text
[Paste Block A + Block B]

TASK: Implement Module 11 – Background Jobs.

1. Queues: critical (expire_holds, promote_waitlist, confirm retries), notifications
   (send_ticket_email, send_sms, user notices), maintenance (open_runs, prepare_charts,
   run_invariant_checks, process_refunds, snapshot_metrics, cleanup_logs).
   CELERY_TASK_ROUTES in settings; acks_late=True, task_reject_on_worker_lost=True,
   worker_prefetch_multiplier=1, soft/hard time limits per task (critical 20/30 s).
2. Tasks (each a thin wrapper calling a service; each idempotent):
   - expire_holds every 30 s: logic of fn_release_expired_holds in Python through
     run_txn("EXPIRE") using FOR UPDATE SKIP LOCKED on seat_holds, batch 500; deletes Redis
     seat keys; broadcasts seats and user event HOLD_EXPIRED; invalidates cache.
   - promote_waitlist(run_id, class_code, quota_code, cancellation_id) (on demand).
   - open_runs every 10 min; prepare_charts every 5 min (runs departing within 4 h).
   - run_invariant_checks every 60 s (Module 13 service).
   - process_refunds every 2 min for PENDING refunds older than 1 min.
   - snapshot_metrics every 15 s into metrics_snapshots.
   - cleanup_logs daily 02:30 IST: delete lock_events older than 14 days.
   Use django-celery-beat with a data migration that creates these PeriodicTasks.
3. Redis lock per periodic task ("beat:<name>", 60 s) so overlapping runs skip.
4. Structured JSON logs with task name, task_id, duration_ms, result counts.
5. Optional Flower service documented for Module 16.
6. Tests with CELERY_TASK_ALWAYS_EAGER: expire_holds frees exactly the expired holds and
   leaves one being converted (locked in another thread) untouched; periodic tasks
   registered; overlapping-run lock works.

DONE WHEN: an expired hold's seats become AVAILABLE within 30 s with beat running.
```

## Module 12 – Real-Time Seat Map & Notifications (Django Channels)

Goal: every viewer of a coach sees berth changes within a second, and each user gets personal booking updates.

```text
[Paste Block A + Block B]

TASK: Implement Module 12 – Real-Time (app: realtime).

1. realtime/middleware.py JwtAuthMiddleware: reads ?token=<access JWT> from the query
   string, validates with simplejwt, sets scope["user"] (AnonymousUser if invalid).
2. Consumers (AsyncJsonWebsocketConsumer):
   - SeatMapConsumer ws/runs/<run_id>/coaches/<run_coach_id>/ : allow anonymous viewers;
     join group seatmap_<run_id>_<run_coach_id>; on connect send {"type":"snapshot"} with
     the current seat map for from/to given in the query string (calls Module 5 service via
     database_sync_to_async).
   - UserConsumer ws/me/ : requires auth (close 4401 otherwise); group user_<id>.
   - Both: client sends {"type":"ping"} every 25 s, server answers {"type":"pong","ts"};
     server closes idle sockets after 70 s.
3. realtime/publish.py (sync functions used by services, safe inside on_commit):
   seat_changed(run_id, run_coach_id, seat_id, segments:[from,to], status, hold_expires_at,
   by_user_id) and user_event(user_id, event, payload). Message format:
   {"type":"seat.update","seat_id":..,"from_seq":..,"to_seq":..,"status":..,
    "hold_expires_at":..,"version":<monotonic ms timestamp>}
   user events: BOOKING_CONFIRMED, HOLD_EXPIRED, WAITLIST_PROMOTED, PAYMENT_FAILED,
   PAYMENT_REFUNDED, BOOKING_CANCELLED.
   Replace every stub from earlier modules with these real calls. Group sends for the
   same transaction are batched into one "seat.batch" message.
4. routing.py, update asgi.py; channels-redis layer in base settings.
5. Tests with channels.testing.WebsocketCommunicator: connect + snapshot; hold in another
   thread produces seat.update on the socket only after commit (not on rollback);
   unauthenticated ws/me closes 4401; ping/pong.

DONE WHEN: two browser tabs on the same coach see each other's holds within 1 s.
```

## Module 13 – Invariant Checker, Monitoring & Alerts

Goal: the system continuously proves it is correct and shows its health on dashboards.

```text
[Paste Block A + Block B]

TASK: Implement Module 13 – Monitoring (app: monitoring).

1. monitoring/invariants.py: run_all_checks() executes one SQL query per invariant_t:
   DOUBLE_BOOKING (two CNF passengers mapped to the same seat-segment, plus any
   seat_segment_inventory BOOKED row whose passenger is not CNF), CAPACITY_MISMATCH (from
   v_seat_availability), ORPHAN_HOLD (ACTIVE hold expired > 5 s, or HELD segment whose hold
   is not ACTIVE), WL_ORDER_BROKEN (duplicate or out-of-order positions vs enqueued_at, or
   a WL passenger promoted while an earlier fitting one stayed), CNF_WITHOUT_SEAT.
   Insert invariant_violations (dedupe: one open row per code + details hash) and raise
   alerts (DOUBLE_BOOKING and CNF_WITHOUT_SEAT = CRITICAL, others WARNING).
2. Prometheus (django-prometheus + prometheus_client): counters rail_hold_total{result},
   rail_booking_total{status}, rail_txn_abort_total{reason,strategy},
   rail_deadlock_total{source}, rail_txn_retry_total{strategy}, rail_invariant_violation_total
   {code}; histograms rail_hold_latency_seconds{strategy}, rail_booking_latency_seconds,
   rail_lock_wait_seconds; gauges rail_active_holds, rail_wl_backlog{class},
   rail_ws_connections. Exposed at /metrics (protected by IP allow list in prod).
3. Alert rules raised in code: p95 hold latency > 500 ms for 5 min (LATENCY), > 5
   deadlocks/min (DEADLOCK), expired-but-active holds (HOLD_STUCK), WL backlog growing
   (QUEUE_BACKLOG). Plus infra/prometheus/alerts.yml with the same rules.
4. infra/grafana/dashboards/railway.json: panels for throughput, p50/p95/p99 latency,
   aborts by reason, deadlocks, retries, active holds, WL backlog, invariant violations
   (must be flat at 0), strategy currently active. Provisioning files for datasource and
   dashboard.
5. Admin APIs (IsOps): GET /api/v1/monitoring/summary (last 15 min KPIs + current
   strategy), GET /api/v1/monitoring/alerts?open=true, POST .../alerts/{id}/ack,
   GET /api/v1/monitoring/invariants?open=true, POST /api/v1/monitoring/invariants/run,
   GET /api/v1/monitoring/snapshots?since= (for the live chart). Strategy GET/PUT stays in
   Module 7.
6. django-silk only in dev settings.
7. Tests: seed a deliberate double booking with raw SQL that bypasses services (disable
   the CHECK only inside the test transaction if needed) and assert a CRITICAL alert; clean
   DB gives zero violations; metrics endpoint exposes the custom names.

DONE WHEN: Grafana shows live panels during a Locust run and the invariant panel stays 0.
```

## Module 14 – React + TypeScript Frontend

Goal: a fast, accessible passenger app and an admin console that follow Block C. The frontend is large, so run it as four prompts (14A–14D) in order.

### 14A – Foundation, design system and auth

```text
[Paste Block A + Block B + Block C]

TASK: Module 14A – frontend foundation.
1. frontend/ with Vite + React 18 + TS (strict), Tailwind configured with Block C tokens
   (light + dark), @fontsource/inter and jetbrains-mono, ESLint (typescript-eslint,
   react-hooks, jsx-a11y), Prettier, Vitest + RTL + jsdom, MSW for API mocks in tests.
2. Folder layout: src/{api,components/ui,components/layout,features/{auth,search,seatmap,
   booking,bookings,pnr,admin},hooks,lib,routes,styles,types}.
3. src/api/schema.d.ts generated by `npm run gen:api` (openapi-typescript from
   ../backend openapi.json). src/api/client.ts: axios instance baseURL /api/v1, attaches
   access token, on 401 performs ONE refresh (queue concurrent requests while refreshing),
   on refresh failure logs out and redirects to /login?next=. Maps error JSON to ApiError
   {code, message, details}.
4. Auth: AuthProvider (tokens in memory + refresh token in localStorage wrapped in
   try/catch), useAuth(), RequireAuth and RequireRole(roles) route guards.
5. Build every component in Block C "COMPONENT LIBRARY" with typed props, dark mode,
   focus-visible rings and a Vitest test each. Layouts: PassengerShell, AdminShell,
   BookingStepper.
6. Pages: /login, /register (react-hook-form + zod mirroring backend rules), /404,
   /account (profile edit, change password). Theme toggle persisted.
DONE WHEN: npm run lint, typecheck, test, build all pass; login works against the backend.
```

### 14B – Search, results and seat map with live updates

```text
[Paste Block A + Block B + Block C]

TASK: Module 14B – search and seat selection.
1. / (home): hero with SearchForm (station Combobox using /catalog/stations, swap button,
   date, class, quota). Recent searches chips.
2. /search?from&to&date&class&quota: results list of TrainCard (Block C rules), filters in a
   Drawer on mobile/sidebar on desktop (departure time buckets, class, train type, only
   available), sort (departure, duration, fare). Skeletons while loading; EmptyState with
   "try next day" buttons (-1 / +1 day).
3. /runs/:runId/seats?from&to&class&quota: coach tabs (from /inventory/.../coaches),
   SeatMap drawn from /seatmap, SeatLegend, selection limited to passenger count chosen
   (1-6 stepper) or "Auto-allocate for me" toggle. Berth component with aria-label and
   arrow-key grid navigation.
4. useSeatSocket(runId, coachId, from, to): WebSocket to /ws/runs/.../ with token, ping every
   25 s, exponential reconnect (1s,2s,4s..max 15s) with LiveDot status; on reconnect refetch
   snapshot. Merge seat.update / seat.batch into the TanStack Query cache by seat_id,
   ignoring messages with older version.
5. Optimistic flow: clicking "Hold seats" marks selected berths HELD-by-me immediately,
   calls POST /booking/holds (with Idempotency-Key uuid); on 409 SEAT_TAKEN roll back those
   berths, show toast naming the berth(s), keep the rest selected; on 409 NO_SEATS show a
   dialog offering RAC/WL booking with current numbers. If a socket update marks a selected
   berth as taken by someone else, deselect it and toast "Berth 23 was just taken by
   another passenger".
6. On hold success navigate to /book/:holdId/passengers.
DONE WHEN: tests cover optimistic rollback on 409 and socket merge; two tabs show live changes.
```

### 14C – Passengers, payment, ticket, bookings, PNR, cancel

```text
[Paste Block A + Block B + Block C]

TASK: Module 14C – booking completion.
1. /book/:holdId/passengers: hold CountdownTimer in the stepper (from expires_at, server
   time offset corrected), passenger form array (name, age 5-125, gender, berth preference,
   concession), "save as frequent traveller" in localStorage, fare summary card.
   Leaving the page asks to release the hold (DELETE) via confirm Dialog.
2. /book/:holdId/pay: method choice, POST /payments/order; Razorpay Checkout script loaded
   lazily; on success POST /payments/verify; in fake mode show "Simulate success / fail"
   buttons. Listen on ws/me for BOOKING_CONFIRMED / PAYMENT_FAILED as a fallback.
   Countdown expiry modal per Block C.
3. /booking/:pnr: confirmation with success animation (reduced-motion aware), E-ticket
   view (print styles, QR), Download PDF, Share link.
4. /bookings: tabs Upcoming / Past / Cancelled, BookingCard with status Badges per passenger
   (CNF/RAC n/WL n/CAN), live status change via ws/me events (toast + badge pulse).
5. /pnr (public): PNR input (10 digits, mono), result table from /pnr-status.
6. Cancel: from booking detail, Dialog with passenger checkboxes, refund estimate
   (computed by backend preview endpoint GET /bookings/{pnr}/cancel-preview – add it to
   the backend if missing), confirm, then status updates.
DONE WHEN: an end-to-end fake-payment booking works in the browser and component tests
cover CountdownTimer, passenger form validation and cancel dialog.
```

### 14D – Admin console

```text
[Paste Block A + Block B + Block C]

TASK: Module 14D – admin & ops console under /admin (RequireRole ADMIN or OPS).
1. Runs & Seats: table of runs with filters, "Open run" action, run detail with coach seat
   map in admin mode (multi-select berths -> Block/Unblock with reason).
2. Strategy switcher: radio cards for GLOBAL, FINE_GRAINED, PESSIMISTIC_2PL, OPTIMISTIC with a
   one-line description each, isolation select, confirm Dialog, PUT /concurrency/config.
3. Live metrics: StatCards (TPS, p95 latency, abort rate, active holds, deadlocks/min) and
   line charts (Recharts) polling /monitoring/snapshots every 5 s; colours from Block C.
4. Alerts log with severity Badges and Acknowledge; Invariants page with "Run now" and a
   big green "0 violations" state; Deadlock log with expandable cycle (txn -> resource
   chain) and Lock events search by txn_id.
DONE WHEN: ADMIN can switch strategy and see it on the metrics page; PASSENGER gets 403 page.
```

## Module 15 – Testing & Load Testing (Proof of No Double Booking)

Goal: automated evidence that no strategy ever double-books, plus measured performance for each strategy.

```text
[Paste Block A + Block B]

TASK: Implement Module 15 – Testing & Load Testing.

1. backend/tests/factories.py: factory_boy factories for every model (respecting composite
   keys and FKs) plus builders: make_open_run(train, coaches={"SL":2}) and
   make_booking(run, from, to, pax=2).
2. Fill coverage gaps: services and strategies unit tests, API tests per endpoint (auth,
   permissions, validation errors, error shape). Use pytest.mark.django_db(transaction=True)
   for anything that needs real locks. Mark slow tests @pytest.mark.slow.
3. tests/concurrency/test_no_double_booking.py: parametrize over 4 strategies x 3
   isolation levels; 200 threads try to hold AND confirm the same seat-segment (fake
   payment); assert 1 success, 199 clean failures (SEAT_TAKEN / NO_SEATS), zero 5xx-type
   exceptions, and run_all_checks() returns no violations. A second scenario: 200 threads
   on overlapping ranges (A>C, B>D, C>E) of 5 seats; verify per segment at most one
   passenger. Third: mixed hold/cancel/promote storm for 30 s.
4. load/locustfile.py: user classes Browser (search, seatmap; weight 6), Booker (search ->
   hold -> fake pay -> confirm; weight 3), Canceller (cancel own booking; weight 1) and
   HotSeat scenario (everyone targets the same 4 berths at a Tatkal-like 10:00 burst,
   LoadTestShape ramp 0->500 users in 60 s). Seed users via a management command
   seed_load_users 1000. Export CSV with --csv.
5. load/compare_strategies.py: for each strategy (PUT /concurrency/config), run Locust
   headless for N minutes, collect throughput, p95 latency, abort rate, deadlocks, retries
   from CSV + /monitoring/summary, insert rail.load_test_runs, then write
   reports/strategy_comparison.md, .csv and PNG charts (matplotlib: grouped bars for
   throughput and p95, line for abort rate). double_bookings must be 0 (DB CHECK enforces).
6. Coverage >= 85% for backend (pytest --cov --cov-fail-under=85); frontend Vitest
   coverage report.

DONE WHEN: `make test` (incl. slow) passes, coverage >= 85%, and
reports/strategy_comparison.md exists with all four strategies.
```

## Module 16 – Deployment & DevOps

Goal: the whole system starts with one command and every push is linted, tested and built.

```text
[Paste Block A + Block B]

TASK: Implement Module 16 – Deployment & DevOps.

1. backend/Dockerfile (multi-stage: builder with uv/pip wheels, runtime python:3.14-slim
   with WeasyPrint system libs, non-root user, collectstatic). frontend/Dockerfile
   (node:20 build -> nginx:alpine serve).
2. infra/docker-compose.yml services: postgres:18.3 (named volume mounted at /var/lib/postgresql – the 18+ image keeps
   data in /var/lib/postgresql/18/docker – healthcheck pg_isready),
   redis:7 (healthcheck), migrate (one-shot: migrate + seed_demo when SEED=1), web
   (gunicorn config.asgi:application -k uvicorn.workers.UvicornWorker -w 4), celery-worker
   (-Q critical,notifications,maintenance), celery-beat, nginx, frontend, prometheus,
   grafana (provisioned dashboard), flower (profile "debug"). depends_on with
   condition: service_healthy.
3. infra/nginx/nginx.conf: / -> React build with SPA fallback; /api/ and /admin/ -> web;
   /ws/ -> web with Upgrade/Connection headers and proxy_read_timeout 75s; /static/;
   gzip; security headers; client_max_body_size 2m; /metrics only from internal network.
4. .github/workflows/ci.yml: jobs lint (ruff, black --check, mypy, eslint, tsc),
   backend-test (services postgres:18.3 + redis:7, pytest with coverage gate), frontend-test,
   build-images (docker buildx, push to GHCR on main), optional locust-smoke (60 s,
   fail if error rate > 1% or any invariant violation).
5. Makefile targets: up, down, logs, migrate, seed, test, load, compare, schema.
6. docs/PRODUCTION_CHECKLIST.md: DEBUG off, SECRET_KEY from env, ALLOWED_HOSTS, CORS and
   CSRF trusted origins, secure + HttpOnly cookies, HSTS, Razorpay live keys + webhook
   secret, DB backups (pg_dump cron), Redis persistence, log retention, Grafana password,
   rate limits reviewed, silk disabled.

DONE WHEN: `make up` on a clean machine serves the app at http://localhost, a booking
completes in fake mode, Grafana shows data, and CI is green.
```

## Final verification checklist (run after Module 16)

- [ ] `make up` from a fresh clone works with only `.env` copied from `.env.example`.
- [ ] Search SBC to UBL shows train 16589 with correct availability.
- [ ] Two browsers on the same coach see each other's holds within 1 second.
- [ ] A hold expires after 10 minutes and the berths turn green again.
- [ ] Cancelling a confirmed berth promotes RAC 1 to CNF and WL 1 to RAC, and both users are notified.
- [ ] The 200-thread test passes for all 4 strategies and 3 isolation levels.
- [ ] The invariant panel in Grafana stays at 0 during the hot-seat Locust run.
- [ ] `reports/strategy_comparison.md` compares throughput, p95 latency, abort rate and deadlocks.
- [ ] Lighthouse accessibility score is 90 or higher on Search, Seat Map and Passengers pages.

## If Claude gets stuck or drifts

| Symptom | Reply to send |
| --- | --- |
| Output cut off mid-file | "Continue exactly from the last complete line of \<file>." |
| Placeholders like "..." appear | "Rewrite \<file> completely. No placeholders, per Block A." |
| Table or column name differs from the SQL | "Use the exact name from railway\_reservation\_schema\_pg.sql (Block B, D1)." |
| A module changes an earlier public API | "Keep the earlier signature; add a new function instead." |
| Concurrency test is flaky | "Show the failing transaction\_log and lock\_events rows, find the race, fix it in the strategy, rerun 3 times." |
