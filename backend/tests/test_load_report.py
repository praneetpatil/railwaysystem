"""The comparison report helpers (no server, database or Locust needed)."""

import csv
from pathlib import Path

from load.compare_strategies import (
    STRATEGIES,
    Result,
    build_result,
    parse_locust_stats,
    render_markdown,
    write_charts,
    write_csv,
)

HEADER = ["Type", "Name", "Request Count", "Failure Count", "Requests/s", "95%"]


def _stats_csv(path: Path) -> Path:
    rows = [
        ["POST", "POST /booking/holds", "120", "3", "4.0", "310"],
        ["", "Aggregated", "900", "10", "30.5", "180"],
    ]
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        w.writerows(rows)
    return path


def _result(
    strategy: str, bookings_per_s: float = 1.0, p95: float = 100.0, doubles: int = 0
) -> Result:
    return Result(
        strategy=strategy, isolation="READ_COMMITTED", run_id=1, users=50, duration_s=60.0,
        requests=500, failures=2, req_per_s=8.3, bookings=60, bookings_per_s=bookings_per_s,
        p95_ms=p95, hold_p95_ms=p95 * 2, commits=100, aborts=10, abort_rate=0.0909,
        retries=7, deadlocks=0, double_bookings=doubles,
    )  # fmt: skip


def test_parse_locust_stats_reads_every_endpoint(tmp_path: Path) -> None:
    stats = parse_locust_stats(_stats_csv(tmp_path / "x_stats.csv"))
    assert stats["Aggregated"] == {"requests": 900.0, "failures": 10.0, "rps": 30.5, "p95": 180.0}
    assert stats["POST /booking/holds"]["p95"] == 310.0


def test_build_result_combines_locust_and_database_numbers(tmp_path: Path) -> None:
    stats = parse_locust_stats(_stats_csv(tmp_path / "x_stats.csv"))
    db = {
        "commits": 90,
        "aborts": 10,
        "retries": 4,
        "deadlocks": 1,
        "bookings": 30,
        "double_bookings": 0,
    }
    r = build_result("OPTIMISTIC", "READ_COMMITTED", 9, 100, 60.0, stats, db)
    assert (r.requests, r.failures, r.p95_ms, r.hold_p95_ms) == (900, 10, 180.0, 310.0)
    assert r.bookings_per_s == 0.5 and r.abort_rate == 0.1 and r.deadlocks == 1


def test_build_result_survives_an_empty_run() -> None:
    db = {
        "commits": 0,
        "aborts": 0,
        "retries": 0,
        "deadlocks": 0,
        "bookings": 0,
        "double_bookings": 0,
    }
    r = build_result("GLOBAL", "SERIALIZABLE", 1, 1, 0.0, {}, db)
    assert r.abort_rate == 0.0 and r.bookings_per_s == 0.0 and r.requests == 0


def test_markdown_names_the_winners_and_flags_double_bookings() -> None:
    rows = [
        _result("GLOBAL", 1.0, 300.0),
        _result("FINE_GRAINED", 4.0, 90.0),
        _result("OPTIMISTIC", 2.0, 120.0),
    ]
    md = render_markdown(rows, "mixed", "2026-11-23 10:00")
    assert md.startswith("# Strategy comparison")
    assert "| FINE_GRAINED |" in md and "| GLOBAL |" in md
    assert "Highest booking throughput: **FINE_GRAINED**" in md
    assert "Lowest p95 latency: **FINE_GRAINED**" in md
    assert "**0** (as required)" in md
    bad = render_markdown([_result("GLOBAL", doubles=2)], "mixed", "now")
    assert "FAILURE" in bad


def test_csv_and_charts_are_written(tmp_path: Path) -> None:
    rows = [_result(s, i + 1.0, 100.0 + i) for i, s in enumerate(STRATEGIES)]
    write_csv(rows, tmp_path / "c.csv")
    with (tmp_path / "c.csv").open() as fh:
        read = list(csv.DictReader(fh))
    assert [r["strategy"] for r in read] == STRATEGIES
    charts = write_charts(rows, tmp_path)
    assert {p.name for p in charts} == {"throughput.png", "latency_p95.png", "abort_rate.png"}
    assert all(p.stat().st_size > 1000 for p in charts)
