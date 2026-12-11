"""Custom model fields."""

from typing import Any

from django.db import models


class PgEnumField(models.CharField):  # type: ignore[type-arg]
    """CharField stored in a native PostgreSQL enum type.

    ``db_type`` returns the enum name. psycopg 3 sends Python ``str`` as an
    "unknown"-typed literal, so PostgreSQL casts it to the enum automatically.
    """

    def __init__(self, *args: Any, enum_name: str, **kwargs: Any) -> None:
        """Store the PostgreSQL enum type name (e.g. ``seat_status_t``)."""
        self.enum_name = enum_name
        kwargs.setdefault("max_length", 30)
        super().__init__(*args, **kwargs)

    def db_type(self, connection: Any) -> str:
        """Return the enum type name as the column type."""
        return self.enum_name

    def deconstruct(self) -> tuple[str, str, Any, dict[str, Any]]:
        """Include ``enum_name`` so migrations round-trip."""
        name, path, args, kwargs = super().deconstruct()
        kwargs["enum_name"] = self.enum_name
        return name, path, args, kwargs
