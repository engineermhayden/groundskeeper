from datetime import timedelta

from django.db import migrations
from django.utils import timezone

DEFAULTS = [
    ("generate-due-work-orders", "workorders.generate_due_work_orders", 3600),
    ("monitoring-sync-subscriptions", "monitoring.sync_subscriptions", 300),
    ("monitoring-system-health", "monitoring.run_system_health_check", 120),
]


def configure(apps, schema_editor):
    entry = apps.get_model("core", "ScheduledCheck")
    db = schema_editor.connection
    has_beat = "django_celery_beat_periodictask" in db.introspection.table_names()
    now = timezone.now()
    for name, task, seconds in DEFAULTS:
        rows = []
        if has_beat:
            with db.cursor() as cur:
                cur.execute("""
                    SELECT p.name, p.enabled, p.last_run_at, p.start_time, p.expires,
                           p.one_off, p.total_run_count, i.every, i.period, p.args, p.kwargs
                      FROM django_celery_beat_periodictask p
                      LEFT JOIN django_celery_beat_intervalschedule i ON i.id = p.interval_id
                     WHERE p.task = %s
                """, [task])
                rows = cur.fetchall()
        if not rows:
            entry.objects.create(name=name, task=task, interval=timedelta(seconds=seconds), next_run=now)
        for label, enabled, last, start, expiry, once, count, every, period, args, kwargs in rows:
            if enabled and (every is None or args not in ("[]", "") or kwargs not in ("{}", "")):
                raise RuntimeError(f"Convert customized schedule {label!r} to a parameterless interval before upgrade.")
            interval = timedelta(**{period: every}) if every is not None else timedelta(seconds=seconds)
            entry.objects.create(name=label, task=task, enabled=enabled and not (once and count),
                                 interval=interval, next_run=max(last + interval if last else now, start or now),
                                 one_off=once, expires=expiry)


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(configure, migrations.RunPython.noop)]
