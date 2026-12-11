"""Refunds without a cancellation (late payments) get a reason (Module 10, decision D8)."""
from django.db import migrations


class Migration(migrations.Migration):
    """refunds.cancellation_id becomes NULLABLE; add refunds.reason."""

    dependencies = [("core", "0003_payments_gateway_order_id")]
    operations = [
        migrations.RunSQL(
            sql=(
                "ALTER TABLE rail.refunds ALTER COLUMN cancellation_id DROP NOT NULL;"
                "ALTER TABLE rail.refunds ADD COLUMN reason VARCHAR(40);"
            ),
            reverse_sql=(
                "ALTER TABLE rail.refunds DROP COLUMN reason;"
                "ALTER TABLE rail.refunds ALTER COLUMN cancellation_id SET NOT NULL;"
            ),
        )
    ]
