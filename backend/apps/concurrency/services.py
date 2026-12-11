"""Facade of the concurrency engine (stable import path for the booking services)."""

from apps.concurrency.config import CcConfig, get_active_config, set_active_config
from apps.concurrency.errors import DeadlockVictim, LockTimeout, VersionConflict
from apps.concurrency.strategies import STRATEGIES, SegmentRow
from apps.concurrency.txn import TxnContext, abort_reason_for, is_retryable, run_txn

__all__ = [
    "STRATEGIES",
    "CcConfig",
    "DeadlockVictim",
    "LockTimeout",
    "SegmentRow",
    "TxnContext",
    "VersionConflict",
    "abort_reason_for",
    "get_active_config",
    "is_retryable",
    "run_txn",
    "set_active_config",
]
