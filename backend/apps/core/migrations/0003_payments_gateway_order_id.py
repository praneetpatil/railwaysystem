"""Add rail.payments.gateway_order_id (decision D8)."""
from django.db import migrations


class Migration(migrations.Migration):
    """Razorpay order id, unique when present."""

    dependencies = [("core", "0002_users_last_login")]
    operations = [
        migrations.RunSQL(
            sql="ALTER TABLE rail.payments ADD COLUMN gateway_order_id VARCHAR(64) UNIQUE NULL;",
            reverse_sql="ALTER TABLE rail.payments DROP COLUMN gateway_order_id;",
        )
    ]
