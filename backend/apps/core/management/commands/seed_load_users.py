"""``manage.py seed_load_users 1000``: passengers for the Locust load tests.

Creates ``load0001@load.test`` ... with one shared password (default ``Load@12345``). Existing
users are left alone, so the command can be run again with a larger count. All rows are made in
one INSERT with a single password hash (hashing a thousand passwords one by one takes minutes).
"""

from typing import Any

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandParser

from apps.accounts.models import Role, User


def load_email(n: int) -> str:
    """Email of load user ``n`` (1-based)."""
    return f"load{n:04d}@load.test"


class Command(BaseCommand):
    """Create passengers for load testing."""

    help = "Create N load-test passengers (load0001@load.test ...)."

    def add_arguments(self, parser: CommandParser) -> None:
        """``count`` and ``--password``."""
        parser.add_argument("count", type=int, nargs="?", default=1000)
        parser.add_argument("--password", default="Load@12345")

    def handle(self, *args: Any, **opts: Any) -> None:
        """Insert the missing users."""
        count: int = opts["count"]
        role = Role.objects.get(role_code="PASSENGER")
        existing = set(
            User.objects.filter(email__endswith="@load.test").values_list("email", flat=True)
        )
        hashed = make_password(opts["password"])
        new = [
            User(
                email=load_email(n),
                username=f"load{n:04d}",
                role=role,
                full_name=f"Load User {n:04d}",
                mobile=f"9{n % 10**9:09d}"[:10],
                gender="M",
                password=hashed,
            )
            for n in range(1, count + 1)
            if load_email(n) not in existing
        ]
        User.objects.bulk_create(new, batch_size=500)
        self.stdout.write(
            self.style.SUCCESS(
                f"{len(new)} load users created, {count - len(new)} already existed "
                f"(login: {load_email(1)} / {opts['password']})"
            )
        )
