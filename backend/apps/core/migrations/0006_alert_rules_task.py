"""Schedule the alert-rule evaluation every minute (Module 13)."""
from django.db import migrations

NAME = "evaluate-alerts"


def create(apps, schema_editor):  # type: ignore[no-untyped-def]
    """Create or update the periodic task."""
    from datetime import datetime, timezone

    Interval = apps.get_model("django_celery_beat", "IntervalSchedule")
    Periodic = apps.get_model("django_celery_beat", "PeriodicTask")
    Changed = apps.get_model("django_celery_beat", "PeriodicTasks")
    interval, _ = Interval.objects.get_or_create(every=60, period="seconds")
    Periodic.objects.update_or_create(
        name=NAME,
        defaults={"task": "monitoring.evaluate_alerts", "queue": "maintenance", "enabled": True,
                  "interval": interval, "crontab": None,
                  "description": "Evaluate latency, deadlock, stuck-hold and waitlist alert rules"},
    )  # fmt: skip
    Changed.objects.update_or_create(ident=1, defaults={"last_update": datetime.now(timezone.utc)})


def remove(apps, schema_editor):  # type: ignore[no-untyped-def]
    """Delete the periodic task."""
    apps.get_model("django_celery_beat", "PeriodicTask").objects.filter(name=NAME).delete()


class Migration(migrations.Migration):
    """Data migration: one more beat task."""

    dependencies = [("core", "0005_periodic_tasks")]
    operations = [migrations.RunPython(create, remove)]
