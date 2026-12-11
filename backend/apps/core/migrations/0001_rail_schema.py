"""Create schema ``rail`` by running db/railway_reservation_schema_pg.sql (decision D1)."""
import re
from pathlib import Path

from django.db import migrations

SQL_FILE = Path(__file__).resolve().parents[3] / "db" / "railway_reservation_schema_pg.sql"


def load_schema_sql() -> str:
    """Read the schema file, dropping everything up to ``\connect`` and making CREATE SCHEMA idempotent."""
    lines = SQL_FILE.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower().startswith("\connect"):
            lines = lines[i + 1 :]
            break
    sql = "\n".join(lines)
    return re.sub(r"CREATE SCHEMA\s+rail\s*;", "CREATE SCHEMA IF NOT EXISTS rail;", sql, count=1, flags=re.I)


class Migration(migrations.Migration):
    """Run the original schema script."""

    initial = True
    dependencies: list[tuple[str, str]] = []
    operations = [
        migrations.RunSQL(sql=load_schema_sql(), reverse_sql="DROP SCHEMA rail CASCADE;"),
    ]
