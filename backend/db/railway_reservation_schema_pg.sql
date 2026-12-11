-- =====================================================================
--  Concurrent Railway Seat Allocation and Reservation System
--  Indian Railway Reservation System - PostgreSQL 14+ Database Schema
--  Project : Praneet Patil (01FE24BCS019) | Guide: Dr. Vijayalaxmi M
--  KLE Technological University, School of CSE
-- ---------------------------------------------------------------------
--  Run:  psql -U postgres -f railway_reservation_schema_pg.sql
--  (creates database railway_reservation and schema "rail")
--
--  Module map
--    M1  User & Access            : roles, users, user_sessions
--    M2  Inventory                : stations, trains, train_routes, train_running_days,
--                                   travel_classes, quotas, coach_types, berth_layouts,
--                                   train_coach_composition, train_runs, route_segments,
--                                   run_coaches, seats, seat_segment_inventory,
--                                   class_availability
--    M3  Search / Fare            : fare_rules, v_seat_availability
--    M4  Request Queue            : booking_requests
--    M5/M6 Locks & Deadlocks      : lock_events, deadlock_events
--    M7  Holds / TTL              : seat_holds, seat_hold_items
--    M8  Booking Transactions     : bookings (PNR), booking_passengers, payments
--    M10 Cancellation / RAC / WL  : waitlist_queue, cancellations, promotion_history, refunds
--    M11 Audit / WAL              : transaction_log, audit_log
--    M12 Invariants               : invariant_violations, v_invariant_check
--    M13 Metrics                  : metrics_snapshots, alerts
--    M14 Load tests               : load_test_runs
--
--  PostgreSQL features used for concurrency
--    * MVCC + row locks: SELECT ... FOR UPDATE (pessimistic / 2PL)
--    * FOR UPDATE SKIP LOCKED: workers pull from the FIFO queue without blocking
--    * version column: optimistic concurrency
--    * SET LOCAL lock_timeout: bounded lock waits (no permanent stall)
--    * built-in deadlock detector (deadlock_timeout) + app wait-for graph
--    * WAL: durability of committed bookings
--    * LISTEN/NOTIFY: pushes seat changes to the live dashboard
-- =====================================================================

-- User Name: postgres
-- Password: PRPatil@5077
-- Server : Localhost
-- Port : 5432

DROP DATABASE IF EXISTS railway_reservation;
CREATE DATABASE railway_reservation ENCODING 'UTF8';
\connect railway_reservation

CREATE SCHEMA rail;
SET search_path = rail, public;
CREATE EXTENSION IF NOT EXISTS pgcrypto;             -- gen_random_uuid(), crypt()
CREATE EXTENSION IF NOT EXISTS btree_gist;            -- equality in EXCLUDE constraints

-- Recommended for the booking path (switchable per strategy under test):
-- ALTER DATABASE railway_reservation SET default_transaction_isolation = 'read committed';
-- ALTER DATABASE railway_reservation SET deadlock_timeout = '500ms';

-- =====================================================================
-- ENUMERATED TYPES
-- =====================================================================
CREATE TYPE gender_t         AS ENUM ('M','F','T');
CREATE TYPE id_proof_t       AS ENUM ('AADHAAR','PAN','PASSPORT','VOTER_ID','DL');
CREATE TYPE train_type_t     AS ENUM ('RAJDHANI','SHATABDI','VANDE_BHARAT','DURONTO','SUPERFAST',
                                      'MAIL_EXPRESS','PASSENGER','GARIB_RATH','HUMSAFAR');
CREATE TYPE berth_t          AS ENUM ('LB','MB','UB','SL','SU','WS','MS','AS');
CREATE TYPE berth_pref_t     AS ENUM ('LB','MB','UB','SL','SU','WS','AS','NONE');
CREATE TYPE run_status_t     AS ENUM ('SCHEDULED','OPEN','CHARTED','DEPARTED','CANCELLED');
CREATE TYPE seat_status_t    AS ENUM ('AVAILABLE','HELD','BOOKED','BLOCKED');
CREATE TYPE request_type_t   AS ENUM ('BOOK','CANCEL','ENQUIRY');
CREATE TYPE channel_t        AS ENUM ('WEB','COUNTER','SIMULATOR');
CREATE TYPE request_status_t AS ENUM ('QUEUED','PROCESSING','DONE','FAILED','TIMED_OUT');
CREATE TYPE hold_status_t    AS ENUM ('ACTIVE','CONVERTED','EXPIRED','RELEASED');
CREATE TYPE booking_status_t AS ENUM ('CONFIRMED','RAC','WAITLISTED','PARTIALLY_CANCELLED',
                                      'CANCELLED','CHART_DROPPED');
CREATE TYPE pax_status_t     AS ENUM ('CNF','RAC','WL','CAN');
CREATE TYPE queue_type_t     AS ENUM ('RAC','WL');
CREATE TYPE pay_method_t     AS ENUM ('UPI','CARD','NETBANKING','WALLET','CASH');
CREATE TYPE pay_status_t     AS ENUM ('INITIATED','SUCCESS','FAILED','TIMEOUT','REFUNDED');
CREATE TYPE refund_status_t  AS ENUM ('PENDING','PROCESSED','FAILED');
CREATE TYPE txn_type_t       AS ENUM ('HOLD','BOOK','CANCEL','PROMOTE','EXPIRE','ROLLBACK');
CREATE TYPE lock_strategy_t  AS ENUM ('GLOBAL','FINE_GRAINED','PESSIMISTIC_2PL','OPTIMISTIC');
CREATE TYPE isolation_t      AS ENUM ('READ_COMMITTED','REPEATABLE_READ','SERIALIZABLE');
CREATE TYPE txn_status_t     AS ENUM ('BEGIN','PREPARED','COMMITTED','ABORTED');
CREATE TYPE abort_reason_t   AS ENUM ('DEADLOCK_VICTIM','LOCK_TIMEOUT','VERSION_CONFLICT',
                                      'SERIALIZATION_FAILURE','PAYMENT_FAILED','HOLD_EXPIRED',
                                      'NO_SEATS','ERROR');
CREATE TYPE entity_t         AS ENUM ('SEAT_SEGMENT','HOLD','BOOKING','PASSENGER','PAYMENT','QUEUE','RUN');
CREATE TYPE lock_event_t     AS ENUM ('REQUEST','GRANTED','RELEASED','TIMEOUT','ABORTED');
CREATE TYPE deadlock_src_t   AS ENUM ('APP_WAIT_FOR_GRAPH','POSTGRES');
CREATE TYPE invariant_t      AS ENUM ('DOUBLE_BOOKING','CAPACITY_MISMATCH','ORPHAN_HOLD',
                                      'WL_ORDER_BROKEN','CNF_WITHOUT_SEAT');
CREATE TYPE severity_t       AS ENUM ('INFO','WARNING','CRITICAL');
CREATE TYPE alert_src_t      AS ENUM ('INVARIANT','DEADLOCK','LATENCY','HOLD_STUCK','QUEUE_BACKLOG','SYSTEM');

-- Generic trigger: keep updated_at current.
CREATE FUNCTION trg_touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END $$;

-- =====================================================================
-- M1. USER & ACCESS MANAGEMENT
-- =====================================================================
CREATE TABLE roles (
  role_id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  role_code    VARCHAR(20) NOT NULL UNIQUE,         -- PASSENGER, CLERK, ADMIN, OPS
  description  VARCHAR(100)
);

CREATE TABLE users (
  user_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  role_id        SMALLINT     NOT NULL REFERENCES roles(role_id),
  username       VARCHAR(50)  NOT NULL UNIQUE,
  email          VARCHAR(120) NOT NULL UNIQUE,
  mobile         CHAR(10)     NOT NULL CHECK (mobile ~ '^[6-9][0-9]{9}$'),
  password_hash  VARCHAR(255) NOT NULL,              -- crypt(pwd, gen_salt('bf'))
  full_name      VARCHAR(100) NOT NULL,
  gender         gender_t     NOT NULL,
  date_of_birth  DATE,
  id_proof_type  id_proof_t,
  id_proof_no    VARCHAR(30),
  counter_code   VARCHAR(20),                        -- for reservation clerks
  is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
  created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE TRIGGER users_touch BEFORE UPDATE ON users
  FOR EACH ROW EXECUTE FUNCTION trg_touch_updated_at();

CREATE TABLE user_sessions (
  session_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  ip_address   INET,
  user_agent   VARCHAR(255),
  issued_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at   TIMESTAMPTZ NOT NULL,
  revoked      BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX idx_sess_user ON user_sessions (user_id, expires_at);

-- =====================================================================
-- M2. TRAIN & SEAT INVENTORY (static master data)
-- =====================================================================
CREATE TABLE stations (
  station_code  VARCHAR(5)   PRIMARY KEY,            -- SBC, UBL, NDLS, CSMT
  station_name  VARCHAR(100) NOT NULL,
  city          VARCHAR(60)  NOT NULL,
  state         VARCHAR(60)  NOT NULL,
  zone_code     VARCHAR(5)   NOT NULL                -- SWR, CR, NR ...
);
CREATE INDEX idx_station_city ON stations (city);

CREATE TABLE trains (
  train_no     CHAR(5) PRIMARY KEY CHECK (train_no ~ '^[0-9]{5}$'),
  train_name   VARCHAR(100) NOT NULL,
  train_type   train_type_t NOT NULL,
  source_code  VARCHAR(5) NOT NULL REFERENCES stations(station_code),
  dest_code    VARCHAR(5) NOT NULL REFERENCES stations(station_code),
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (source_code <> dest_code)
);

-- Ordered stoppages; stop_seq 1 = origin. Segment k = stop k -> stop k+1.
CREATE TABLE train_routes (
  train_no        CHAR(5)    NOT NULL REFERENCES trains(train_no),
  stop_seq        SMALLINT   NOT NULL CHECK (stop_seq >= 1),
  station_code    VARCHAR(5) NOT NULL REFERENCES stations(station_code),
  arrival_time    TIME,                              -- NULL at origin
  departure_time  TIME,                              -- NULL at destination
  day_offset      SMALLINT   NOT NULL DEFAULT 0,     -- day 0,1,2 of journey
  distance_km     SMALLINT   NOT NULL CHECK (distance_km >= 0),
  platform_no     VARCHAR(5),
  PRIMARY KEY (train_no, stop_seq),
  UNIQUE (train_no, station_code)
);
CREATE INDEX idx_route_station ON train_routes (station_code, train_no);  -- trains between stations

CREATE TABLE train_running_days (
  train_no  CHAR(5)  NOT NULL REFERENCES trains(train_no),
  weekday   SMALLINT NOT NULL CHECK (weekday BETWEEN 1 AND 7),   -- ISO: 1=Mon..7=Sun
  PRIMARY KEY (train_no, weekday)
);

CREATE TABLE travel_classes (
  class_code    VARCHAR(3) PRIMARY KEY,              -- 1A,2A,3A,3E,SL,CC,EC,2S
  class_name    VARCHAR(40) NOT NULL,
  rac_allowed   BOOLEAN  NOT NULL DEFAULT FALSE,
  rac_per_coach SMALLINT NOT NULL DEFAULT 0          -- side-lower berths shared by 2
);

CREATE TABLE quotas (
  quota_code        VARCHAR(3) PRIMARY KEY,          -- GN, TQ, PT, LD, SS, HP, DF
  quota_name        VARCHAR(40) NOT NULL,
  opens_days_before SMALLINT NOT NULL,               -- GN=60, TQ=1
  opens_at_time     TIME,                            -- TQ AC 10:00, non-AC 11:00
  refundable        BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE coach_types (
  coach_type_id  SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  class_code     VARCHAR(3) NOT NULL REFERENCES travel_classes(class_code),
  coach_prefix   VARCHAR(3) NOT NULL,                -- S, B, A, H, C
  total_berths   SMALLINT   NOT NULL CHECK (total_berths > 0)
);

CREATE TABLE berth_layouts (
  coach_type_id  SMALLINT NOT NULL REFERENCES coach_types(coach_type_id),
  berth_no       SMALLINT NOT NULL,
  berth_type     berth_t  NOT NULL,
  compartment_no SMALLINT NOT NULL,                  -- adjacency for group booking
  is_rac_berth   BOOLEAN  NOT NULL DEFAULT FALSE,
  PRIMARY KEY (coach_type_id, berth_no)
);

CREATE TABLE train_coach_composition (
  train_no       CHAR(5)    NOT NULL REFERENCES trains(train_no),
  coach_label    VARCHAR(4) NOT NULL,                -- S1, B2
  coach_type_id  SMALLINT   NOT NULL REFERENCES coach_types(coach_type_id),
  position_no    SMALLINT   NOT NULL,
  PRIMARY KEY (train_no, coach_label)
);

-- =====================================================================
-- M2. RUN-TIME INVENTORY (per journey date) - concurrency hot spot
-- =====================================================================
CREATE TABLE train_runs (
  run_id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  train_no          CHAR(5) NOT NULL REFERENCES trains(train_no),
  journey_date      DATE    NOT NULL,
  booking_opens_at  TIMESTAMPTZ NOT NULL,
  chart_prepared    BOOLEAN NOT NULL DEFAULT FALSE,
  chart_prepared_at TIMESTAMPTZ,
  run_status        run_status_t NOT NULL DEFAULT 'SCHEDULED',
  UNIQUE (train_no, journey_date)
);

CREATE TABLE route_segments (
  run_id        BIGINT     NOT NULL REFERENCES train_runs(run_id) ON DELETE CASCADE,
  segment_no    SMALLINT   NOT NULL,                 -- = from stop_seq
  from_station  VARCHAR(5) NOT NULL REFERENCES stations(station_code),
  to_station    VARCHAR(5) NOT NULL REFERENCES stations(station_code),
  PRIMARY KEY (run_id, segment_no)
);

CREATE TABLE run_coaches (
  run_coach_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id         BIGINT     NOT NULL REFERENCES train_runs(run_id) ON DELETE CASCADE,
  coach_label    VARCHAR(4) NOT NULL,
  coach_type_id  SMALLINT   NOT NULL REFERENCES coach_types(coach_type_id),
  UNIQUE (run_id, coach_label)
);

CREATE TABLE seats (
  seat_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_coach_id   BIGINT   NOT NULL REFERENCES run_coaches(run_coach_id) ON DELETE CASCADE,
  berth_no       SMALLINT NOT NULL,
  berth_type     berth_t  NOT NULL,
  compartment_no SMALLINT NOT NULL,
  quota_code     VARCHAR(3) NOT NULL DEFAULT 'GN' REFERENCES quotas(quota_code),
  UNIQUE (run_coach_id, berth_no)
);

-- THE core concurrency table: one row per (seat, segment) of a run.
-- * PK guarantees a seat-segment exists exactly once.
-- * Pessimistic : SELECT ... FOR UPDATE in (seat_id, segment_no) order.
-- * Optimistic  : UPDATE ... SET version = version+1 WHERE version = :v.
-- * CHECK: a seat-segment refers to at most one hold OR one passenger.
CREATE TABLE seat_segment_inventory (
  seat_id       BIGINT     NOT NULL REFERENCES seats(seat_id) ON DELETE CASCADE,
  segment_no    SMALLINT   NOT NULL,
  run_id        BIGINT     NOT NULL,                 -- denormalised for range scans
  class_code    VARCHAR(3) NOT NULL REFERENCES travel_classes(class_code),
  quota_code    VARCHAR(3) NOT NULL REFERENCES quotas(quota_code),
  status        seat_status_t NOT NULL DEFAULT 'AVAILABLE',
  hold_id       BIGINT,                              -- FK added after seat_holds
  passenger_id  BIGINT,                              -- FK added after booking_passengers
  version       INTEGER    NOT NULL DEFAULT 0,
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (seat_id, segment_no),
  FOREIGN KEY (run_id, segment_no) REFERENCES route_segments(run_id, segment_no),
  CONSTRAINT chk_ssi_state CHECK (
       (status = 'AVAILABLE' AND hold_id IS NULL     AND passenger_id IS NULL)
    OR (status = 'HELD'      AND hold_id IS NOT NULL AND passenger_id IS NULL)
    OR (status = 'BOOKED'    AND passenger_id IS NOT NULL)
    OR (status = 'BLOCKED'))
) WITH (fillfactor = 80);                            -- room for HOT updates under heavy churn
CREATE INDEX idx_ssi_search ON seat_segment_inventory (run_id, class_code, quota_code, segment_no)
  WHERE status = 'AVAILABLE';                        -- partial index: only free seats
CREATE INDEX idx_ssi_run    ON seat_segment_inventory (run_id, class_code, quota_code, status);
CREATE INDEX idx_ssi_hold   ON seat_segment_inventory (hold_id)      WHERE hold_id IS NOT NULL;
CREATE INDEX idx_ssi_pax    ON seat_segment_inventory (passenger_id) WHERE passenger_id IS NOT NULL;

CREATE TABLE class_availability (
  run_id        BIGINT     NOT NULL REFERENCES train_runs(run_id) ON DELETE CASCADE,
  class_code    VARCHAR(3) NOT NULL REFERENCES travel_classes(class_code),
  quota_code    VARCHAR(3) NOT NULL REFERENCES quotas(quota_code),
  total_seats   SMALLINT   NOT NULL,
  rac_capacity  SMALLINT   NOT NULL DEFAULT 0,
  wl_limit      SMALLINT   NOT NULL DEFAULT 400,
  next_rac_no   SMALLINT   NOT NULL DEFAULT 1,
  next_wl_no    SMALLINT   NOT NULL DEFAULT 1,
  version       INTEGER    NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, class_code, quota_code)
);

-- =====================================================================
-- M3. FARE
-- =====================================================================
CREATE TABLE fare_rules (
  fare_rule_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  train_type       train_type_t NOT NULL,
  class_code       VARCHAR(3)   NOT NULL REFERENCES travel_classes(class_code),
  quota_code       VARCHAR(3)   NOT NULL DEFAULT 'GN' REFERENCES quotas(quota_code),
  base_per_km      NUMERIC(8,4) NOT NULL,
  min_distance_km  SMALLINT     NOT NULL DEFAULT 0,
  reservation_fee  NUMERIC(8,2) NOT NULL DEFAULT 0,
  superfast_charge NUMERIC(8,2) NOT NULL DEFAULT 0,
  tatkal_pct       NUMERIC(5,2) NOT NULL DEFAULT 0,
  tatkal_min       NUMERIC(8,2) NOT NULL DEFAULT 0,
  tatkal_max       NUMERIC(8,2) NOT NULL DEFAULT 0,
  gst_pct          NUMERIC(5,2) NOT NULL DEFAULT 5.00,
  valid_during     DATERANGE    NOT NULL,            -- e.g. '[2026-04-01,)'
  CONSTRAINT fare_no_overlap EXCLUDE USING gist (    -- no two rules overlap in time
    train_type WITH =, class_code WITH =, quota_code WITH =, valid_during WITH &&)
);

-- =====================================================================
-- M4. REQUEST QUEUE (FIFO + aging). Workers dequeue with
--   SELECT ... ORDER BY priority DESC, request_id FOR UPDATE SKIP LOCKED LIMIT 1
-- =====================================================================
CREATE TABLE booking_requests (
  request_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,  -- monotonic = FIFO
  request_uuid   UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),   -- idempotency key
  user_id        BIGINT     NOT NULL REFERENCES users(user_id),
  run_id         BIGINT     NOT NULL REFERENCES train_runs(run_id),
  class_code     VARCHAR(3) NOT NULL REFERENCES travel_classes(class_code),
  quota_code     VARCHAR(3) NOT NULL REFERENCES quotas(quota_code),
  from_seq       SMALLINT   NOT NULL,
  to_seq         SMALLINT   NOT NULL,
  pax_count      SMALLINT   NOT NULL CHECK (pax_count BETWEEN 1 AND 6),
  request_type   request_type_t   NOT NULL DEFAULT 'BOOK',
  channel        channel_t        NOT NULL DEFAULT 'WEB',
  priority       SMALLINT         NOT NULL DEFAULT 0,               -- raised by aging
  status         request_status_t NOT NULL DEFAULT 'QUEUED',
  worker_thread  VARCHAR(40),
  retry_count    SMALLINT NOT NULL DEFAULT 0,
  failure_reason VARCHAR(255),
  enqueued_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  started_at     TIMESTAMPTZ,
  finished_at    TIMESTAMPTZ,
  CHECK (from_seq < to_seq)
);
CREATE INDEX idx_br_queue ON booking_requests (run_id, class_code, priority DESC, request_id)
  WHERE status = 'QUEUED';

-- =====================================================================
-- M7. SEAT HOLDS (TTL)
-- =====================================================================
CREATE TABLE seat_holds (
  hold_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  request_id  BIGINT NOT NULL REFERENCES booking_requests(request_id),
  user_id     BIGINT NOT NULL REFERENCES users(user_id),
  run_id      BIGINT NOT NULL REFERENCES train_runs(run_id),
  from_seq    SMALLINT NOT NULL,
  to_seq      SMALLINT NOT NULL,
  status      hold_status_t NOT NULL DEFAULT 'ACTIVE',
  created_at  TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  expires_at  TIMESTAMPTZ NOT NULL,                  -- created_at + TTL (e.g. 5 min)
  closed_at   TIMESTAMPTZ,
  CHECK (expires_at > created_at)
);
CREATE INDEX idx_sh_expiry ON seat_holds (expires_at) WHERE status = 'ACTIVE';

CREATE TABLE seat_hold_items (
  hold_id  BIGINT NOT NULL REFERENCES seat_holds(hold_id) ON DELETE CASCADE,
  seat_id  BIGINT NOT NULL REFERENCES seats(seat_id),
  PRIMARY KEY (hold_id, seat_id)
);

ALTER TABLE seat_segment_inventory
  ADD CONSTRAINT fk_ssi_hold FOREIGN KEY (hold_id) REFERENCES seat_holds(hold_id);

-- =====================================================================
-- M8. BOOKINGS (PNR), PASSENGERS, PAYMENTS
-- =====================================================================
CREATE SEQUENCE pnr_seq START 4100000000 MAXVALUE 9999999999;

CREATE TABLE bookings (
  pnr            CHAR(10) PRIMARY KEY DEFAULT nextval('pnr_seq')::text
                   CHECK (pnr ~ '^[0-9]{10}$'),
  request_id     BIGINT NOT NULL UNIQUE REFERENCES booking_requests(request_id),
  hold_id        BIGINT REFERENCES seat_holds(hold_id),
  user_id        BIGINT NOT NULL REFERENCES users(user_id),
  run_id         BIGINT NOT NULL REFERENCES train_runs(run_id),
  class_code     VARCHAR(3) NOT NULL REFERENCES travel_classes(class_code),
  quota_code     VARCHAR(3) NOT NULL REFERENCES quotas(quota_code),
  boarding_code  VARCHAR(5) NOT NULL REFERENCES stations(station_code),
  from_seq       SMALLINT NOT NULL,
  to_seq         SMALLINT NOT NULL,
  pax_count      SMALLINT NOT NULL,
  booking_status booking_status_t NOT NULL,
  total_fare     NUMERIC(10,2) NOT NULL,
  channel        channel_t NOT NULL,
  booked_by      BIGINT REFERENCES users(user_id),   -- clerk for counter tickets
  booked_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  version        INTEGER NOT NULL DEFAULT 0,
  CHECK (from_seq < to_seq)
);
CREATE INDEX idx_bk_user ON bookings (user_id, booked_at DESC);
CREATE INDEX idx_bk_run  ON bookings (run_id, class_code, booking_status);

CREATE TABLE booking_passengers (
  passenger_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  pnr              CHAR(10) NOT NULL REFERENCES bookings(pnr) ON DELETE CASCADE,
  pax_seq          SMALLINT NOT NULL,
  name             VARCHAR(60) NOT NULL,
  age              SMALLINT NOT NULL CHECK (age BETWEEN 5 AND 125),
  gender           gender_t NOT NULL,
  berth_preference berth_pref_t NOT NULL DEFAULT 'NONE',
  concession_code  VARCHAR(10),
  booking_status   pax_status_t NOT NULL CHECK (booking_status <> 'CAN'),
  booking_position SMALLINT,                         -- RAC/WL number at booking
  current_status   pax_status_t NOT NULL,
  current_position SMALLINT,
  seat_id          BIGINT REFERENCES seats(seat_id),
  fare             NUMERIC(10,2) NOT NULL,
  UNIQUE (pnr, pax_seq),
  CONSTRAINT chk_bp_cnf CHECK (current_status <> 'CNF' OR seat_id IS NOT NULL)
);
CREATE INDEX idx_bp_seat ON booking_passengers (seat_id) WHERE seat_id IS NOT NULL;

ALTER TABLE seat_segment_inventory
  ADD CONSTRAINT fk_ssi_pax FOREIGN KEY (passenger_id) REFERENCES booking_passengers(passenger_id);

CREATE TABLE payments (
  payment_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  hold_id           BIGINT NOT NULL REFERENCES seat_holds(hold_id),
  pnr               CHAR(10) REFERENCES bookings(pnr),
  gateway_txn_ref   VARCHAR(64) UNIQUE,
  amount            NUMERIC(10,2) NOT NULL CHECK (amount > 0),
  method            pay_method_t NOT NULL,
  status            pay_status_t NOT NULL DEFAULT 'INITIATED',
  simulated_delay_ms INTEGER,
  initiated_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  completed_at      TIMESTAMPTZ
);
CREATE INDEX idx_pay_status ON payments (status, initiated_at);

-- =====================================================================
-- M10. RAC / WAITLIST, CANCELLATION, REFUND
-- =====================================================================
CREATE TABLE waitlist_queue (
  wq_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id         BIGINT     NOT NULL REFERENCES train_runs(run_id),
  class_code     VARCHAR(3) NOT NULL,
  quota_code     VARCHAR(3) NOT NULL,
  queue_type     queue_type_t NOT NULL,
  queue_position SMALLINT   NOT NULL,                -- RAC 5 / WL 23
  passenger_id   BIGINT     NOT NULL UNIQUE REFERENCES booking_passengers(passenger_id) ON DELETE CASCADE,
  from_seq       SMALLINT   NOT NULL,
  to_seq         SMALLINT   NOT NULL,
  enqueued_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (run_id, class_code, quota_code, queue_type, queue_position)
);

CREATE TABLE cancellations (
  cancellation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  pnr             CHAR(10) NOT NULL REFERENCES bookings(pnr),
  passenger_id    BIGINT   NOT NULL UNIQUE REFERENCES booking_passengers(passenger_id),
  cancelled_by    BIGINT   NOT NULL REFERENCES users(user_id),
  reason          VARCHAR(255),
  status_before   pax_status_t NOT NULL,
  freed_seat_id   BIGINT REFERENCES seats(seat_id),
  cancelled_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE promotion_history (
  promotion_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  cancellation_id BIGINT NOT NULL REFERENCES cancellations(cancellation_id),
  passenger_id    BIGINT NOT NULL REFERENCES booking_passengers(passenger_id),
  from_status     queue_type_t NOT NULL,
  from_position   SMALLINT NOT NULL,
  to_status       pax_status_t NOT NULL CHECK (to_status IN ('CNF','RAC')),
  to_seat_id      BIGINT REFERENCES seats(seat_id),
  promoted_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE refunds (
  refund_id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  cancellation_id     BIGINT NOT NULL REFERENCES cancellations(cancellation_id),
  payment_id          BIGINT NOT NULL REFERENCES payments(payment_id),
  cancellation_charge NUMERIC(10,2) NOT NULL DEFAULT 0,
  refund_amount       NUMERIC(10,2) NOT NULL CHECK (refund_amount >= 0),
  status              refund_status_t NOT NULL DEFAULT 'PENDING',
  processed_at        TIMESTAMPTZ
);

-- =====================================================================
-- M11. TRANSACTION LOG & AUDIT LOG
-- =====================================================================
CREATE TABLE transaction_log (
  txn_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  request_id      BIGINT REFERENCES booking_requests(request_id),
  txn_type        txn_type_t      NOT NULL,
  lock_strategy   lock_strategy_t NOT NULL,
  isolation_level isolation_t     NOT NULL,
  status          txn_status_t    NOT NULL DEFAULT 'BEGIN',
  abort_reason    abort_reason_t,
  retry_no        SMALLINT NOT NULL DEFAULT 0,
  pg_xid          XID8 DEFAULT pg_current_xact_id(), -- link to PostgreSQL transaction
  started_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  ended_at        TIMESTAMPTZ,
  latency_ms      NUMERIC(12,3) GENERATED ALWAYS AS
                    (EXTRACT(EPOCH FROM (ended_at - started_at)) * 1000) STORED
);
CREATE INDEX idx_tl_status ON transaction_log (status, started_at);

-- Every seat-state change traceable to a txn_id (NFR-5.3). Partition by month if large.
CREATE TABLE audit_log (
  audit_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  txn_id        UUID,
  actor_user_id BIGINT,
  entity_type   entity_t NOT NULL,
  entity_id     VARCHAR(40) NOT NULL,
  action        VARCHAR(30) NOT NULL,                -- HOLD, COMMIT, ROLLBACK, CANCEL, PROMOTE
  old_value     JSONB,
  new_value     JSONB,
  logged_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX idx_audit_txn    ON audit_log (txn_id);
CREATE INDEX idx_audit_entity ON audit_log (entity_type, entity_id, logged_at);
CREATE INDEX idx_audit_time   ON audit_log USING brin (logged_at);

-- =====================================================================
-- M5/M6. LOCK & DEADLOCK MONITORING
-- =====================================================================
CREATE TABLE lock_events (
  lock_event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  txn_id        UUID NOT NULL,
  resource_key  VARCHAR(60) NOT NULL,                -- seat:1234:seg:3
  event_type    lock_event_t NOT NULL,
  wait_ms       INTEGER,
  thread_name   VARCHAR(40),
  event_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX idx_le_txn  ON lock_events (txn_id);
CREATE INDEX idx_le_time ON lock_events USING brin (event_at);

CREATE TABLE deadlock_events (
  deadlock_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  detected_by     deadlock_src_t NOT NULL,
  cycle_txns      JSONB NOT NULL,                    -- ["txnA","txnB","txnC"]
  cycle_resources JSONB,
  victim_txn_id   UUID NOT NULL,
  victim_retried  BOOLEAN NOT NULL DEFAULT FALSE,
  detected_at     TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

-- =====================================================================
-- M12/M13. INVARIANTS, METRICS, ALERTS
-- =====================================================================
CREATE TABLE invariant_violations (
  violation_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  invariant_code invariant_t NOT NULL,
  run_id         BIGINT,
  details        JSONB NOT NULL,
  detected_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  resolved       BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX idx_iv_open ON invariant_violations (detected_at) WHERE NOT resolved;

CREATE TABLE load_test_runs (
  load_test_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  scenario_name       VARCHAR(60) NOT NULL,          -- 'Tatkal 10:00 burst'
  lock_strategy       lock_strategy_t NOT NULL,
  isolation_level     isolation_t NOT NULL,
  concurrent_users    INTEGER NOT NULL,
  total_requests      INTEGER NOT NULL,
  hold_ttl_sec        SMALLINT NOT NULL,
  payment_fail_pct    NUMERIC(5,2) NOT NULL DEFAULT 0,
  successful_bookings INTEGER,
  failed_requests     INTEGER,
  double_bookings     INTEGER CHECK (double_bookings = 0),  -- success criterion
  deadlocks           INTEGER,
  avg_throughput_tps  NUMERIC(10,2),
  p95_latency_ms      NUMERIC(10,2),
  started_at          TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  finished_at         TIMESTAMPTZ
);

CREATE TABLE metrics_snapshots (
  snapshot_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  load_test_id     BIGINT REFERENCES load_test_runs(load_test_id),
  captured_at      TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  throughput_tps   NUMERIC(10,2) NOT NULL,
  latency_p50_ms   NUMERIC(10,2),
  latency_p95_ms   NUMERIC(10,2),
  latency_p99_ms   NUMERIC(10,2),
  avg_lock_wait_ms NUMERIC(10,2),
  active_holds     INTEGER,
  queue_depth      INTEGER,
  commits          INTEGER,
  aborts           INTEGER,
  deadlocks        INTEGER,
  active_threads   SMALLINT
);
CREATE INDEX idx_ms_time ON metrics_snapshots USING brin (captured_at);

CREATE TABLE alerts (
  alert_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  severity        severity_t  NOT NULL,
  source          alert_src_t NOT NULL,
  message         VARCHAR(255) NOT NULL,
  ref_id          VARCHAR(40),
  raised_at       TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
  acknowledged_by BIGINT REFERENCES users(user_id),
  acknowledged_at TIMESTAMPTZ
);
CREATE INDEX idx_al_open ON alerts (severity, raised_at) WHERE acknowledged_at IS NULL;

-- =====================================================================
-- TRIGGERS: audit + live dashboard feed (async, off the booking path)
-- =====================================================================
CREATE FUNCTION trg_ssi_audit_notify() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := clock_timestamp();
  IF NEW.status IS DISTINCT FROM OLD.status THEN
    INSERT INTO audit_log (txn_id, entity_type, entity_id, action, old_value, new_value)
    VALUES (NULLIF(current_setting('rail.txn_id', true), '')::uuid,
            'SEAT_SEGMENT', NEW.seat_id || ':' || NEW.segment_no, NEW.status::text,
            jsonb_build_object('status', OLD.status, 'hold_id', OLD.hold_id, 'pax', OLD.passenger_id),
            jsonb_build_object('status', NEW.status, 'hold_id', NEW.hold_id, 'pax', NEW.passenger_id));
    -- Delivered only on COMMIT; dashboard server does LISTEN seat_changes.
    PERFORM pg_notify('seat_changes', json_build_object(
      'run', NEW.run_id, 'class', NEW.class_code, 'seat', NEW.seat_id,
      'seg', NEW.segment_no, 'status', NEW.status)::text);
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER ssi_audit BEFORE UPDATE ON seat_segment_inventory
  FOR EACH ROW EXECUTE FUNCTION trg_ssi_audit_notify();

-- =====================================================================
-- VIEWS
-- =====================================================================
CREATE VIEW v_seat_availability AS
SELECT run_id, class_code, quota_code, segment_no,
       COUNT(*) FILTER (WHERE status = 'AVAILABLE') AS available,
       COUNT(*) FILTER (WHERE status = 'HELD')      AS held,
       COUNT(*) FILTER (WHERE status = 'BOOKED')    AS booked,
       COUNT(*) FILTER (WHERE status = 'BLOCKED')   AS blocked,
       COUNT(*)                                     AS capacity
FROM seat_segment_inventory
GROUP BY run_id, class_code, quota_code, segment_no;

-- Invariants: booked + held + available (+ blocked) = capacity; no double booking;
-- no CNF passenger without a seat; no expired hold still holding seats.
CREATE VIEW v_invariant_check AS
SELECT 'CAPACITY_MISMATCH'::invariant_t AS invariant_code, run_id,
       jsonb_build_object('class', class_code, 'segment', segment_no,
                          'accounted', available + held + booked + blocked, 'capacity', capacity) AS details
FROM v_seat_availability
WHERE available + held + booked + blocked <> capacity
UNION ALL
SELECT 'DOUBLE_BOOKING', s.run_id,
       jsonb_build_object('seat', s.seat_id, 'segment', s.segment_no, 'passengers', COUNT(*))
FROM booking_passengers p
JOIN bookings b ON b.pnr = p.pnr
JOIN seat_segment_inventory s
  ON s.seat_id = p.seat_id AND s.segment_no >= b.from_seq AND s.segment_no < b.to_seq
WHERE p.current_status = 'CNF'
GROUP BY s.run_id, s.seat_id, s.segment_no
HAVING COUNT(*) > 1
UNION ALL
SELECT 'ORPHAN_HOLD', h.run_id,
       jsonb_build_object('hold', h.hold_id, 'expired_since', now() - h.expires_at)
FROM seat_holds h
WHERE h.status = 'ACTIVE' AND h.expires_at < now() - INTERVAL '5 seconds';

CREATE VIEW v_pnr_status AS
SELECT b.pnr, b.run_id, t.train_no, t.train_name, r.journey_date, b.class_code, b.quota_code,
       p.pax_seq, p.name, p.age, p.gender,
       p.booking_status || COALESCE('/' || p.booking_position, '') AS booking_status,
       p.current_status || COALESCE('/' || p.current_position, '')
         || COALESCE(' ' || rc.coach_label || '/' || se.berth_no || '/' || se.berth_type, '') AS current_status
FROM bookings b
JOIN train_runs r         ON r.run_id = b.run_id
JOIN trains t             ON t.train_no = r.train_no
JOIN booking_passengers p ON p.pnr = b.pnr
LEFT JOIN seats se        ON se.seat_id = p.seat_id
LEFT JOIN run_coaches rc  ON rc.run_coach_id = se.run_coach_id;

-- Live lock waits from PostgreSQL itself (for the Ops dashboard).
CREATE VIEW v_live_lock_waits AS
SELECT a.pid, a.state, a.wait_event_type, a.wait_event,
       pg_blocking_pids(a.pid) AS blocked_by,
       now() - a.xact_start   AS txn_age,
       left(a.query, 120)     AS query
FROM pg_stat_activity a
WHERE a.datname = current_database() AND cardinality(pg_blocking_pids(a.pid)) > 0;

-- =====================================================================
-- FUNCTIONS (reference implementation of the critical sections)
-- =====================================================================

-- Pessimistic hold (2PL): lock the range's seat-segment rows in fixed
-- (seat_id, segment_no) order, pick p_pax fully-free seats, mark HELD.
-- Returns hold_id, or NULL if not enough seats (caller -> RAC/WL).
-- Call inside a transaction; lock_timeout bounds every wait.
CREATE FUNCTION fn_hold_seats_pessimistic(
  p_request_id BIGINT, p_user_id BIGINT, p_run_id BIGINT,
  p_class VARCHAR, p_quota VARCHAR, p_from_seq SMALLINT, p_to_seq SMALLINT,
  p_pax SMALLINT, p_ttl INTERVAL DEFAULT INTERVAL '5 minutes')
RETURNS BIGINT LANGUAGE plpgsql AS $$
DECLARE
  v_hold_id BIGINT;
  v_seats   BIGINT[];
BEGIN
  PERFORM set_config('lock_timeout', '5s', true);    -- NFR-2.2: bounded wait

  -- 1. Lock candidate rows in a fixed global order (prevents deadlock cycles).
  PERFORM 1 FROM seat_segment_inventory
  WHERE run_id = p_run_id AND class_code = p_class AND quota_code = p_quota
    AND segment_no >= p_from_seq AND segment_no < p_to_seq
  ORDER BY seat_id, segment_no
  FOR UPDATE;

  -- 2. Seats free on EVERY segment of the journey (lowest ids ~ same compartment).
  SELECT array_agg(seat_id ORDER BY seat_id) INTO v_seats FROM (
    SELECT seat_id
    FROM seat_segment_inventory
    WHERE run_id = p_run_id AND class_code = p_class AND quota_code = p_quota
      AND segment_no >= p_from_seq AND segment_no < p_to_seq
    GROUP BY seat_id
    HAVING bool_and(status = 'AVAILABLE') AND COUNT(*) = p_to_seq - p_from_seq
    ORDER BY seat_id
    LIMIT p_pax) f;

  IF COALESCE(cardinality(v_seats), 0) < p_pax THEN
    RETURN NULL;                                     -- locks released at txn end
  END IF;

  -- 3. Create hold with TTL and mark seat-segments HELD.
  INSERT INTO seat_holds (request_id, user_id, run_id, from_seq, to_seq, expires_at)
  VALUES (p_request_id, p_user_id, p_run_id, p_from_seq, p_to_seq, clock_timestamp() + p_ttl)
  RETURNING hold_id INTO v_hold_id;

  INSERT INTO seat_hold_items (hold_id, seat_id)
  SELECT v_hold_id, unnest(v_seats);

  UPDATE seat_segment_inventory
  SET status = 'HELD', hold_id = v_hold_id, version = version + 1
  WHERE seat_id = ANY (v_seats)
    AND segment_no >= p_from_seq AND segment_no < p_to_seq;

  RETURN v_hold_id;
END $$;

-- Optimistic update of one seat-segment: succeeds only if version unchanged.
-- Returns FALSE on VERSION_CONFLICT -> caller retries.
CREATE FUNCTION fn_hold_segment_optimistic(
  p_seat_id BIGINT, p_segment SMALLINT, p_version INTEGER, p_hold_id BIGINT)
RETURNS BOOLEAN LANGUAGE plpgsql AS $$
BEGIN
  UPDATE seat_segment_inventory
  SET status = 'HELD', hold_id = p_hold_id, version = version + 1
  WHERE seat_id = p_seat_id AND segment_no = p_segment
    AND version = p_version AND status = 'AVAILABLE';
  RETURN FOUND;
END $$;

-- TTL sweeper: release expired holds (hold-expiry thread or pg_cron every second).
-- SKIP LOCKED: never waits on a hold being converted to a booking right now.
CREATE FUNCTION fn_release_expired_holds() RETURNS INTEGER LANGUAGE plpgsql AS $$
DECLARE
  v_ids BIGINT[];
BEGIN
  SELECT array_agg(hold_id) INTO v_ids FROM (
    SELECT hold_id FROM seat_holds
    WHERE status = 'ACTIVE' AND expires_at < clock_timestamp()
    ORDER BY hold_id
    FOR UPDATE SKIP LOCKED) e;

  IF v_ids IS NULL THEN RETURN 0; END IF;

  UPDATE seat_segment_inventory
  SET status = 'AVAILABLE', hold_id = NULL, version = version + 1
  WHERE hold_id = ANY (v_ids) AND status = 'HELD';

  UPDATE seat_holds SET status = 'EXPIRED', closed_at = clock_timestamp()
  WHERE hold_id = ANY (v_ids);

  RETURN cardinality(v_ids);
END $$;

-- Worker dequeue: next FIFO request (aging via priority) without blocking other workers.
CREATE FUNCTION fn_dequeue_request(p_worker VARCHAR) RETURNS BIGINT LANGUAGE plpgsql AS $$
DECLARE
  v_id BIGINT;
BEGIN
  SELECT request_id INTO v_id FROM booking_requests
  WHERE status = 'QUEUED'
  ORDER BY priority DESC, request_id
  FOR UPDATE SKIP LOCKED
  LIMIT 1;

  IF v_id IS NOT NULL THEN
    UPDATE booking_requests
    SET status = 'PROCESSING', worker_thread = p_worker, started_at = clock_timestamp()
    WHERE request_id = v_id;
  END IF;
  RETURN v_id;
END $$;

-- Optional (pg_cron extension):
-- SELECT cron.schedule('release-holds', '1 second', 'SELECT rail.fn_release_expired_holds()');

-- =====================================================================
-- SEED DATA (reference values)
-- =====================================================================
INSERT INTO roles (role_code, description) VALUES
 ('PASSENGER','Books, cancels and enquires tickets'),
 ('CLERK','Reservation counter staff'),
 ('ADMIN','Manages trains and inventory'),
 ('OPS','Monitors dashboard and alerts');

INSERT INTO travel_classes VALUES
 ('1A','AC First Class',FALSE,0),
 ('2A','AC 2 Tier',TRUE,4),
 ('3A','AC 3 Tier',TRUE,8),
 ('3E','AC 3 Economy',TRUE,8),
 ('SL','Sleeper',TRUE,9),
 ('CC','AC Chair Car',FALSE,0),
 ('EC','Executive Chair Car',FALSE,0),
 ('2S','Second Sitting',FALSE,0);

INSERT INTO quotas VALUES
 ('GN','General',60,NULL,TRUE),
 ('TQ','Tatkal',1,'10:00',FALSE),
 ('PT','Premium Tatkal',1,'10:00',FALSE),
 ('LD','Ladies',60,NULL,TRUE),
 ('SS','Senior Citizen / Lower Berth',60,NULL,TRUE),
 ('HP','Divyang (Handicapped)',60,NULL,TRUE),
 ('DF','Defence',60,NULL,TRUE);

INSERT INTO coach_types (class_code, coach_prefix, total_berths) VALUES
 ('SL','S',72),('3A','B',64),('2A','A',46),('1A','H',24),('CC','C',78),('3E','M',83);

INSERT INTO stations VALUES
 ('SBC','KSR Bengaluru','Bengaluru','Karnataka','SWR'),
 ('YPR','Yesvantpur Jn','Bengaluru','Karnataka','SWR'),
 ('DVG','Davangere','Davangere','Karnataka','SWR'),
 ('UBL','SSS Hubballi Jn','Hubballi','Karnataka','SWR'),
 ('LD','Londa Jn','Londa','Karnataka','SWR'),
 ('BGM','Belagavi','Belagavi','Karnataka','SWR');

INSERT INTO trains VALUES
 ('16589','Rani Chennamma Express','MAIL_EXPRESS','SBC','BGM',TRUE);

INSERT INTO train_routes VALUES
 ('16589',1,'SBC',NULL,'21:00',0,0,'1'),
 ('16589',2,'YPR','21:18','21:20',0,6,'3'),
 ('16589',3,'DVG','02:13','02:15',1,262,'1'),
 ('16589',4,'UBL','04:30','04:40',1,405,'2'),
 ('16589',5,'LD','06:10','06:12',1,483,'1'),
 ('16589',6,'BGM','07:35',NULL,1,535,'1');

INSERT INTO train_running_days SELECT '16589', d FROM generate_series(1,7) d;
