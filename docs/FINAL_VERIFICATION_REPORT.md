# RailSeat – Final Verification Report

Date: 26 November 2026. Machine: Windows 11 development laptop (no Docker).
Reference: "Final verification checklist" at the end of
`railapp/Documents/Railway Reservation System – Detailed Module-wise Implementation Prompts.md`.

## Summary

Items 2–9 are verified. Item 6 ran under PostgreSQL's 100-connection limit, so fewer than 200 threads
ran at once. Item 7 used a substitute for Locust and Grafana (see below). Item 1 needs Docker, which
is not installed.

No test ever produced a double booking.

## Checklist results

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | `make up` from a fresh clone works | **Blocked** | Docker is not installed on this laptop. |
| 2 | Search SBC → UBL shows train 16589 with correct availability | **Pass** | 2A 46, 3A 128, SL 288. These match a direct count of fully free berths in `seat_segment_inventory`. |
| 3 | Two browsers on the same coach see each other's holds within 1 second | **Pass** | Two live connections (one logged in, one anonymous) got the hold and the release about 80 ms before the API call returned. |
| 4 | A hold expires after 10 minutes and the berths turn green again | **Pass** | Hold 9 was due to expire at 05:53:15. The live "AVAILABLE" update arrived at 05:53:18, the hold showed `EXPIRED`, and the berth was free again. |
| 5 | Cancelling a confirmed berth promotes RAC 1 to CNF and WL 1 to RAC, and both users are notified | **Pass** | Run on the 25 Dec run (16589, 2A) through the API and the real Celery worker. RAC 1 got the freed berth and WL 1 became RAC. Both users got a live `WAITLIST_PROMOTED` event 4.6 s after the cancel. The demo bookings were cancelled and the blocked berths unblocked afterwards. |
| 6 | 200-thread test passes for all 4 strategies and 3 isolation levels | **Pass, with a limit** | `tests/concurrency/test_no_double_booking.py`: 20 passed in 7 min 21 s, exactly one winner each time and no double bookings. PostgreSQL allows only 100 connections, so fewer than 200 threads ran at once. |
| 7 | Invariant panel stays at 0 during the hot-seat load run | **Pass (substitute method)** | 500 users fought over 4 berths for 2 minutes: 4 bookings, one passenger per berth, 0 double-booked segments, and 0 invariant violations in all 36 checks. See "Item 7 details". |
| 8 | `reports/strategy_comparison.md` compares throughput, p95 latency, abort rate and deadlocks | **Pass** | [backend/reports/strategy_comparison.md](../backend/reports/strategy_comparison.md) covers all four strategies, with 0 double bookings. |
| 9 | Lighthouse accessibility score ≥ 90 on Search, Seat Map and Passengers | **Pass** | Search 95, Seat Map 96, Passengers 96, measured while logged in. |

## Item 7 details

**Method.** Locust would not start because a Windows Application Control policy blocks one of its
files (the same policy also blocks mypy). Instead, a small script repeated the Locust hot-seat
scenario on a test server with rate limits lifted. Users ramped from 0 to 500 over 60 s, and the
run lasted 2 minutes. Each user repeatedly held, ordered and paid for one of the same 4 berths.

Grafana needs Docker, so the app's invariant checker was run directly every 5 s for about
3 minutes, covering the whole burst.

**Correctness results**

| Measure | Result |
|---|---|
| Hot berths | 4 (seat ids 15709–15712, run 35) |
| Bookings | 4, all from holds that became bookings |
| Confirmed passengers per hot berth | 1 each |
| Double-booked seat segments | 0 |
| Invariant violations | 0 in all 36 checks |

**Load results**

| Outcome | Count |
|---|---:|
| Total requests | about 2,640 (22 per second; median 2.05 s, p95 42 s) |
| Lost the race cleanly (`SEAT_TAKEN`) | 479 |
| Could not connect to the server | about 1,390 |
| Server errors (HTTP 500) | 477 |
| Booked | 4 |

All the server errors were PostgreSQL refusing new connections ("too many clients already")
because of its 100-connection limit. The connection failures came from a single server process
being swamped. These limit capacity but caused no wrong bookings.

**Changes left in the development database**

- 1,000 load-test users: `load0001@load.test` … `load1000@load.test`, password `Load@12345`.
- 4 confirmed load-test bookings on the 25 Dec run (16589, 2A, berths 15709–15712).

## Bugs found and fixed during verification

All three fixes are in `backend/config/settings/base.py`; the third also changes `backend/.env` and
`backend/.env.example`.

1. **The Celery worker read only one of its three queues.** A worker started without `-Q` read only
   the `maintenance` queue. Hold expiry, waitlist promotion and ticket emails were never processed,
   and 1,156 jobs were stuck. Settings now declare all three queues (`CELERY_TASK_QUEUES`). Once
   the backlog cleared, 3 overdue holds expired and 13 berths were freed.
2. **Live seat-map connections dropped every 5–15 seconds.** The Redis client library (redis-py 8)
   now gives up on a read after 5 s by default, which cut off quiet connections. The live-update
   layer now waits 30 s (`socket_timeout: 30` in `CHANNEL_LAYERS`).
3. **Every new Redis connection took about 2 seconds.** `REDIS_URL` used `localhost`, which Windows
   tries over IPv6 first, but this Redis listens only on IPv4. It is now `redis://127.0.0.1:6379`.
   Creating a hold dropped from 2.3 s to 0.4 s, and promotion notifications from 9–11 s to 4.6 s.

After these changes, 46 real-time/core tests passed, and ruff and black pass. mypy could not run
because of the Application Control policy.

## Minor accessibility warnings (item 9)

The scores pass, but Lighthouse flagged:

- a few text items with low colour contrast (2 on Search, 2 on Seat Map, 1 on Passengers);
- one skipped heading level on Search;
- accessible names that don't match the visible label text, mostly on the seat-map berths
  (73 on Seat Map, 7 on Search, 1 on Passengers).

## Actions required

1. **Restart the backend services.** The uvicorn server on port 8000, the Celery worker and beat
   that were already running still use the old settings. Restart them from `backend\`:
   ```powershell
   .\tasks.ps1 run
   .\tasks.ps1 worker
   .\tasks.ps1 beat
   ```
2. **Raise PostgreSQL's connection limit.** Set `max_connections = 300` in
   `C:\Program Files\PostgreSQL\18\data\postgresql.conf`, then restart the `postgresql-x64-18`
   service (needs admin). This removes the "too many clients" errors and lets item 6 run with a
   true 200 threads. Then rerun item 6 and the hot-seat load test.
3. **Item 1** needs Docker Desktop: install it, copy `.env.example` to `.env`, and run `make up`.
