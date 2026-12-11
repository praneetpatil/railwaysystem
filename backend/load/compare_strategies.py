"""Compare the four locking strategies under the same load (Module 15).

For each strategy the script

1. switches the running server with ``PUT /concurrency/config`` (admin login),
2. creates a fresh OPEN run with ``manage.py make_load_run`` so every strategy starts equal,
3. runs Locust headless for ``--minutes`` and keeps its CSV files,
4. reads the database for what the load did (committed / aborted transactions, retries,
   deadlocks, confirmed bookings) and checks for double bookings,
5. inserts a ``rail.load_test_runs`` row (the schema's CHECK forces ``double_bookings = 0``).

Then it writes ``reports/strategy_comparison.md`` / ``.csv`` and three PNG charts.

Example (server running, ``seed_load_users 1000`` done, throttling lifted)::

    python -m load.compare_strategies --host http://localhost:8000 --users 100 --minutes 1

Environment: ``LOAD_ADMIN_EMAIL`` / ``LOAD_ADMIN_PASSWORD`` (default the seeded admin).
"""

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, fields
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent
STRATEGIES = ["GLOBAL", "FINE_GRAINED", "PESSIMISTIC_2PL", "OPTIMISTIC"]


@dataclass
class Result:
    """One strategy's measurements."""

    strategy: str
    isolation: str
    run_id: int
    users: int
    duration_s: float
    requests: int
    failures: int
    req_per_s: float
    bookings: int
    bookings_per_s: float
    p95_ms: float
    hold_p95_ms: float
    commits: int
    aborts: int
    abort_rate: float
    retries: int
    deadlocks: int
    double_bookings: int


# --- pure helpers (unit tested) ----------------------------------------------------------------------
READING_NOTES = """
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
"""


def parse_locust_stats(path: Path) -> dict[str, dict[str, float]]:
    """``{endpoint name: {requests, failures, rps, p95}}`` from Locust's ``*_stats.csv``."""
    out: dict[str, dict[str, float]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out[row["Name"]] = {
                "requests": float(row["Request Count"] or 0),
                "failures": float(row["Failure Count"] or 0),
                "rps": float(row["Requests/s"] or 0),
                "p95": float(row["95%"] or 0),
            }
    return out


def build_result(
    strategy: str,
    isolation: str,
    run_id: int,
    users: int,
    duration_s: float,
    stats: dict[str, dict[str, float]],
    db: dict[str, int],
) -> Result:
    """Combine Locust statistics and database counters into one :class:`Result`."""
    total = stats.get("Aggregated", {"requests": 0, "failures": 0, "rps": 0, "p95": 0})
    hold = stats.get("POST /booking/holds", {"p95": 0})
    attempts = db["commits"] + db["aborts"]
    return Result(
        strategy=strategy,
        isolation=isolation,
        run_id=run_id,
        users=users,
        duration_s=round(duration_s, 1),
        requests=int(total["requests"]),
        failures=int(total["failures"]),
        req_per_s=round(total["rps"], 2),
        bookings=db["bookings"],
        bookings_per_s=round(db["bookings"] / duration_s, 3) if duration_s else 0.0,
        p95_ms=round(total["p95"], 1),
        hold_p95_ms=round(hold["p95"], 1),
        commits=db["commits"],
        aborts=db["aborts"],
        abort_rate=round(db["aborts"] / attempts, 4) if attempts else 0.0,
        retries=db["retries"],
        deadlocks=db["deadlocks"],
        double_bookings=db["double_bookings"],
    )


def render_markdown(results: list[Result], scenario: str, generated: str) -> str:
    """The comparison report."""
    lines = [
        "# Strategy comparison",
        "",
        f"Scenario: **{scenario}**. Generated {generated}.",
        "",
        "Same workload, same machine, a fresh run per strategy. `bookings/s` counts confirmed "
        "bookings; `abort rate` is aborted / (committed + aborted) transactions from "
        "`transaction_log`; `double bookings` must be 0 (the database has a CHECK for it).",
        "",
        "| Strategy | Isolation | Users | Requests | Req/s | Bookings | Bookings/s | p95 ms | Hold p95 ms | Abort rate | Retries | Deadlocks | Double bookings |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r.strategy} | {r.isolation} | {r.users} | {r.requests} | {r.req_per_s} | "
            f"{r.bookings} | {r.bookings_per_s} | {r.p95_ms} | {r.hold_p95_ms} | "
            f"{r.abort_rate:.1%} | {r.retries} | {r.deadlocks} | {r.double_bookings} |"
        )
    best = max(results, key=lambda r: r.bookings_per_s) if results else None
    fastest = min(results, key=lambda r: r.p95_ms or float("inf")) if results else None
    lines += [""]
    if best and fastest:
        lines += [
            f"* Highest booking throughput: **{best.strategy}** ({best.bookings_per_s} bookings/s).",
            f"* Lowest p95 latency: **{fastest.strategy}** ({fastest.p95_ms} ms).",
        ]
    ok = all(r.double_bookings == 0 for r in results)
    lines += [
        f"* Double bookings across all strategies: **{sum(r.double_bookings for r in results)}** "
        + ("(as required)." if ok else "(FAILURE: investigate)."),
        "",
        "![Throughput](throughput.png)",
        "![Latency](latency_p95.png)",
        "![Abort rate](abort_rate.png)",
        "",
    ]
    return "\n".join(lines)


def write_csv(results: list[Result], path: Path) -> None:
    """The results as CSV."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=[f.name for f in fields(Result)])
        w.writeheader()
        for r in results:
            w.writerow(asdict(r))


def write_charts(results: list[Result], out_dir: Path) -> list[Path]:
    """Grouped bars for throughput and p95, a line for the abort rate."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = [r.strategy for r in results]
    x = list(range(len(names)))
    paths: list[Path] = []

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(
        [i - 0.2 for i in x],
        [r.bookings_per_s for r in results],
        0.4,
        label="Bookings / s",
        color="#3730A3",
    )
    ax2 = ax.twinx()
    ax2.bar(
        [i + 0.2 for i in x],
        [r.req_per_s for r in results],
        0.4,
        label="Requests / s",
        color="#15803D",
    )
    ax.set_xticks(x, names, rotation=15)
    ax.set_ylabel("bookings / s")
    ax2.set_ylabel("requests / s")
    ax.set_title("Throughput by strategy")
    fig.legend(loc="upper right", bbox_to_anchor=(0.9, 0.88))
    fig.tight_layout()
    paths.append(out_dir / "throughput.png")
    fig.savefig(paths[-1], dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.bar(
        [i - 0.2 for i in x],
        [r.p95_ms for r in results],
        0.4,
        label="All requests p95",
        color="#B45309",
    )
    ax.bar(
        [i + 0.2 for i in x],
        [r.hold_p95_ms for r in results],
        0.4,
        label="Hold p95",
        color="#B91C1C",
    )
    ax.set_xticks(x, names, rotation=15)
    ax.set_ylabel("ms")
    ax.set_title("p95 latency by strategy")
    ax.legend()
    fig.tight_layout()
    paths.append(out_dir / "latency_p95.png")
    fig.savefig(paths[-1], dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(names, [r.abort_rate * 100 for r in results], marker="o", color="#B91C1C")
    ax.set_ylabel("abort rate (%)")
    ax.set_title("Transaction abort rate by strategy")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    paths.append(out_dir / "abort_rate.png")
    fig.savefig(paths[-1], dpi=120)
    plt.close(fig)
    return paths


# --- live run (needs a server, Postgres and Locust) -------------------------------------------------
def _http(host: str, method: str, path: str, token: str | None = None, body: Any = None) -> Any:
    import urllib.request

    req = urllib.request.Request(
        f"{host}/api/v1{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - operator supplied host
        return json.loads(resp.read() or b"null")


def _manage(*args: str) -> str:
    out = subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip().splitlines()[-1]


def collect_db(run_id: int, since: datetime) -> dict[str, int]:
    """Database counters for the window since ``since`` and a double-booking check."""
    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    django.setup()
    from django.db.models import Count, Sum

    from apps.booking.models import Booking
    from apps.concurrency.models import DeadlockEvent, TransactionLog
    from apps.monitoring.invariants import find_violations

    txns = TransactionLog.objects.filter(started_at__gte=since)
    by_status = {r["status"]: r["n"] for r in txns.values("status").annotate(n=Count("txn_id"))}
    retries = txns.aggregate(s=Sum("retry_no"))["s"] or 0
    return {
        "commits": by_status.get("COMMITTED", 0),
        "aborts": by_status.get("ABORTED", 0),
        "retries": int(retries),
        "deadlocks": DeadlockEvent.objects.filter(detected_at__gte=since).count(),
        "bookings": Booking.objects.filter(run_id=run_id).count(),
        "double_bookings": len(find_violations().get("DOUBLE_BOOKING", [])),
    }


def record_load_test(r: Result, scenario: str, started: datetime, finished: datetime) -> None:
    """Insert the ``rail.load_test_runs`` row."""
    from django.conf import settings

    from apps.monitoring.models import LoadTestRun

    LoadTestRun.objects.create(
        scenario_name=scenario[:60],
        lock_strategy=r.strategy,
        isolation_level=r.isolation,
        concurrent_users=r.users,
        total_requests=r.requests,
        hold_ttl_sec=settings.HOLD_TTL_SECONDS,
        payment_fail_pct=settings.FAKE_PAYMENT_FAIL_PCT,
        successful_bookings=r.bookings,
        failed_requests=r.failures,
        double_bookings=r.double_bookings,
        deadlocks=r.deadlocks,
        avg_throughput_tps=r.bookings_per_s,
        p95_latency_ms=r.p95_ms,
        started_at=started,
        finished_at=finished,
    )


def run_one(
    args: argparse.Namespace, strategy: str, index: int, admin_token: str, out_dir: Path
) -> Result:
    """Switch to ``strategy``, load it, measure it."""
    _http(
        args.host,
        "PUT",
        "/concurrency/config/",
        admin_token,
        {"strategy": strategy, "isolation": args.isolation},
    )
    day = (date.today() + timedelta(days=5 + index)).isoformat()
    run_id = json.loads(_manage("make_load_run", "--train", args.train, "--date", day))["run_id"]

    prefix = out_dir / "csv" / f"{args.scenario}_{strategy}"
    prefix.parent.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "LOAD_RUN_ID": str(run_id),
        "LOAD_SCENARIO": args.scenario,
        "LOAD_FROM": args.from_station,
        "LOAD_TO": args.to_station,
        "LOAD_CLASS": args.travel_class,
        "LOAD_DATE": day,
        "LOAD_PEAK_USERS": str(args.users),
    }
    started = datetime.now(UTC)
    t0 = time.monotonic()
    cmd = [
        sys.executable, "-m", "locust", "-f", "load/locustfile.py", "--headless",
        "-u", str(args.users), "-r", str(args.spawn_rate), "-t", f"{int(args.minutes * 60)}s",
        "--host", args.host, "--csv", str(prefix), "--only-summary",
    ]  # fmt: skip
    subprocess.run(cmd, cwd=BACKEND, env=env, check=False)  # exit code 1 just means "some failures"
    duration = time.monotonic() - t0
    finished = datetime.now(UTC)

    stats = parse_locust_stats(Path(f"{prefix}_stats.csv"))
    result = build_result(
        strategy, args.isolation, run_id, args.users, duration, stats, collect_db(run_id, started)
    )
    record_load_test(result, f"{args.scenario} workload", started, finished)
    return result


def main(argv: list[str] | None = None) -> None:
    """Command line entry point."""
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--host", default="http://localhost:8000")
    p.add_argument("--users", type=int, default=100)
    p.add_argument("--spawn-rate", type=int, default=20)
    p.add_argument("--minutes", type=float, default=1.0, help="per strategy")
    p.add_argument("--isolation", default="READ_COMMITTED")
    p.add_argument("--scenario", choices=["mixed", "hotseat"], default="mixed")
    p.add_argument("--train", default="16589")
    p.add_argument("--from-station", default="SBC")
    p.add_argument("--to-station", default="BGM")
    p.add_argument("--travel-class", default="2A")
    p.add_argument("--strategies", nargs="*", default=STRATEGIES)
    p.add_argument("--out", default=str(BACKEND / "reports"))
    args = p.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    admin = _http(
        args.host, "POST", "/auth/login/",
        body={"email": os.environ.get("LOAD_ADMIN_EMAIL", "admin@rail.test"),
              "password": os.environ.get("LOAD_ADMIN_PASSWORD", "Admin@123")},
    )["access"]  # fmt: skip
    original = _http(args.host, "GET", "/concurrency/config/", admin)

    results: list[Result] = []
    try:
        for i, strategy in enumerate(args.strategies):
            print(f"\n=== {strategy} ({i + 1}/{len(args.strategies)}) ===", flush=True)
            results.append(run_one(args, strategy, i, admin, out_dir))
            print(results[-1], flush=True)
    finally:
        _http(
            args.host, "PUT", "/concurrency/config/", admin, original
        )  # leave the server as found

    write_csv(results, out_dir / "strategy_comparison.csv")
    write_charts(results, out_dir)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    (out_dir / "strategy_comparison.md").write_text(
        render_markdown(
            results, f"{args.scenario} ({args.users} users, {args.minutes} min each)", stamp
        ),
        encoding="utf-8",
    )
    print(f"\nReport written to {out_dir / 'strategy_comparison.md'}")
    if any(r.double_bookings for r in results):
        sys.exit("DOUBLE BOOKING DETECTED")


if __name__ == "__main__":
    main()
