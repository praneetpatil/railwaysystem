"""Structured JSON logging of every Celery task: name, id, duration and result counts."""

import logging
import time
from typing import Any

from celery.signals import task_failure, task_postrun, task_prerun

logger = logging.getLogger("celery.tasks")
_started: dict[str, float] = {}


def summarize(result: Any) -> dict[str, Any]:
    """Counts from a task result: ints as-is, dicts' numeric values, list/tuple lengths."""
    if isinstance(result, bool):
        return {"ok": result}
    if isinstance(result, int):
        return {"count": result}
    if isinstance(result, dict):
        out = {
            k: v
            for k, v in result.items()
            if isinstance(v, (int, float, str)) and not isinstance(v, bool)
        }
        return out
    if isinstance(result, (list, tuple)):
        return {"count": len(result)}
    return {}


def _on_prerun(task_id: str | None = None, **_: Any) -> None:
    if task_id:
        _started[task_id] = time.perf_counter()


def _on_postrun(
    task_id: str | None = None,
    task: Any = None,
    retval: Any = None,
    state: str | None = None,
    **_: Any,
) -> None:
    started = _started.pop(task_id, None) if task_id else None
    duration_ms = round((time.perf_counter() - started) * 1000, 1) if started else None
    logger.info(
        "task finished",
        extra={
            "task": getattr(task, "name", "?"),
            "task_id": task_id,
            "state": state,
            "duration_ms": duration_ms,
            "result": summarize(retval),
        },
    )


def _on_failure(
    task_id: str | None = None, sender: Any = None, exception: Any = None, **_: Any
) -> None:
    logger.error(
        "task failed",
        extra={"task": getattr(sender, "name", "?"), "task_id": task_id, "error": repr(exception)},
    )


task_prerun.connect(_on_prerun, weak=False)
task_postrun.connect(_on_postrun, weak=False)
task_failure.connect(_on_failure, weak=False)
