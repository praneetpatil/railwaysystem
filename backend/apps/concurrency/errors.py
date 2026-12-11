"""Internal (retry-signalling) exceptions of the concurrency engine.

They are not ``DomainError`` s: ``run_txn`` retries them and, if retries are exhausted,
turns them into ``TooMuchContention``.
"""


class VersionConflict(Exception):
    """An optimistic or guarded UPDATE found the row changed since it was read."""


class LockTimeout(Exception):
    """An application-level lock could not be acquired in time."""


class DeadlockVictim(Exception):
    """This transaction was chosen to break a cycle in the application wait-for graph."""

    def __init__(self, cycle: list[str], resources: list[str]) -> None:
        """Remember the cycle (transaction ids) and the contended resources."""
        super().__init__(f"deadlock victim in cycle {cycle}")
        self.cycle = cycle
        self.resources = resources
