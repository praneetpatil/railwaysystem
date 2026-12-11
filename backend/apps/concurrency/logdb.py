"""Access to the autonomous ``log`` connection.

With ``CC_LOG_CLOSE_AFTER_WRITE`` the connection is closed after every use and at most
four threads hold one at a time, so hundreds of worker threads need few PostgreSQL
connections. Do not nest ``log_db()`` blocks.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from django.conf import settings
from django.db import connections

LOG_ALIAS = "log"
_semaphore = threading.Semaphore(4)


@contextmanager
def log_db() -> Iterator[str]:
    """Yield the database alias to use for autonomous writes."""
    if getattr(settings, "CC_LOG_CLOSE_AFTER_WRITE", False):
        with _semaphore:
            try:
                yield LOG_ALIAS
            finally:
                connections[LOG_ALIAS].close()
    else:
        yield LOG_ALIAS
