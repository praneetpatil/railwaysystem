"""Register the periodic (beat) tasks in django-celery-beat (Module 11).

Idempotent: re-running updates the rows by name. Intervals are plain schedules; the daily
log cleanup is a crontab in Asia/Kolkata.
"""
from datetime import datetime, timezone

from django.db import migrations

# name, task, ("seconds" | "minutes", every) or ("cron", minute, hour), queue, description
SCHEDULE = [
    ("expire-holds", "booking.expire_holds", ("seconds", 30), "critical",
     "Release holds whose TTL has passed"),
    ("retry-confirmations", "payments.retry_confirmations", ("seconds", 60), "critical",
     "Confirm bookings for payments that succeeded but were not confirmed"),
    ("snapshot-metrics", "monitoring.snapshot_metrics", ("seconds", 15), "maintenance",
     "Write a metrics snapshot"),
    ("run-invariant-checks", "monitoring.run_invariant_checks", ("seconds", 60), "maintenance",
     "Check the booking invariants"),
    ("process-refunds", "payments.process_refunds", ("minutes", 2), "maintenance",
     "Retry PENDING refunds older than a minute"),
    ("prepare-charts", "waitlist.prepare_charts", ("minutes", 5), "maintenance",
     "Chart runs departing within 4 hours"),
    ("open-runs", "inventory.open_runs", ("minutes", 10), "maintenance",
     "Open runs whose booking window has started"),
    ("cleanup-logs", "monitoring.cleanup_logs", ("cron", "30", "2"), "maintenance",
     "Delete lock events older than 14 days (02:30 IST)"),
]  # fmt: skip


def create_schedule(apps, schema_editor):  # type: ignore[no-untyped-def]
    """Create or update the PeriodicTask rows."""
    Interval = apps.get_model("django_celery_beat", "IntervalSchedule")
    Crontab = apps.get_model("django_celery_beat", "CrontabSchedule")
    Periodic = apps.get_model("django_celery_beat", "PeriodicTask")
    Changed = apps.get_model("django_celery_beat", "PeriodicTasks")
    for name, task, when, queue, description in SCHEDULE:
        defaults = {"task": task, "queue": queue, "enabled": True, "description": description,
                    "interval": None, "crontab": None}  # fmt: skip
        if when[0] == "cron":
            crontab, _ = Crontab.objects.get_or_create(
                minute=when[1], hour=when[2], day_of_week="*", day_of_month="*",
                month_of_year="*", timezone="Asia/Kolkata",
            )  # fmt: skip
            defaults["crontab"] = crontab
        else:
            interval, _ = Interval.objects.get_or_create(every=when[1], period=when[0])
            defaults["interval"] = interval
        Periodic.objects.update_or_create(name=name, defaults=defaults)
    # tell a running beat scheduler that the schedule changed
    Changed.objects.update_or_create(ident=1, defaults={"last_update": datetime.now(timezone.utc)})


def remove_schedule(apps, schema_editor):  # type: ignore[no-untyped-def]
    """Delete the rows created by :func:`create_schedule`."""
    Periodic = apps.get_model("django_celery_beat", "PeriodicTask")
    Periodic.objects.filter(name__in=[row[0] for row in SCHEDULE]).delete()


class Migration(migrations.Migration):
    """Data migration: the beat schedule."""

    dependencies = [
        ("core", "0004_refunds_late_payment"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]
    operations = [migrations.RunPython(create_schedule, remove_schedule)]
