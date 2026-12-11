# Strategy comparison

Scenario: **mixed (60 users, 1.0 min each)**. Generated 2026-11-23 06:17.

Same workload, same machine, a fresh run per strategy. `bookings/s` counts confirmed bookings; `abort rate` is aborted / (committed + aborted) transactions from `transaction_log`; `double bookings` must be 0 (the database has a CHECK for it).

| Strategy | Isolation | Users | Requests | Req/s | Bookings | Bookings/s | p95 ms | Hold p95 ms | Abort rate | Retries | Deadlocks | Double bookings |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| GLOBAL | READ_COMMITTED | 60 | 629 | 10.59 | 48 | 0.788 | 8800.0 | 9500.0 | 0.0% | 0 | 0 | 0 |
| FINE_GRAINED | READ_COMMITTED | 60 | 647 | 10.88 | 46 | 0.758 | 8500.0 | 9500.0 | 0.0% | 0 | 0 | 0 |
| PESSIMISTIC_2PL | READ_COMMITTED | 60 | 615 | 10.36 | 35 | 0.577 | 9000.0 | 9400.0 | 0.0% | 0 | 0 | 0 |
| OPTIMISTIC | READ_COMMITTED | 60 | 620 | 10.45 | 38 | 0.626 | 8800.0 | 9800.0 | 0.0% | 0 | 0 | 0 |

* Highest booking throughput: **GLOBAL** (0.788 bookings/s).
* Lowest p95 latency: **FINE_GRAINED** (8500.0 ms).
* Double bookings across all strategies: **0** (as required).

![Throughput](throughput.png)
![Latency](latency_p95.png)
![Abort rate](abort_rate.png)

## How to read these numbers

* Measured on one laptop: the API (a single uvicorn process with an in-process Redis stand-in), PostgreSQL
  and the Locust load generator all share the same CPU, and every request also does inline work (e-mail,
  SMS, ticket tasks run eagerly without a Celery worker). Throughput is therefore limited by the server
  process (about 10 requests / s), not by the locking strategy, and the differences between strategies
  are within run-to-run noise.
* The workload spreads over many berths, so there was almost no contention: no aborts, retries or
  deadlocks occurred. Contention is exercised by the `LOAD_SCENARIO=hotseat` burst and by the 200-thread
  tests in `tests/concurrency/`, which prove correctness (exactly one winner, zero double bookings).
* For meaningful throughput numbers run the same command against the production-like stack
  (several uvicorn workers, real Redis, Celery worker, load generator on another machine).
