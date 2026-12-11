"""Add rail.users.last_login (decision D5)."""
from django.db import migrations


class Migration(migrations.Migration):
    """Django's AbstractBaseUser needs last_login."""

    dependencies = [("core", "0001_rail_schema")]
    operations = [
        migrations.RunSQL(
            sql="ALTER TABLE rail.users ADD COLUMN last_login TIMESTAMPTZ NULL;",
            reverse_sql="ALTER TABLE rail.users DROP COLUMN last_login;",
        )
    ]
