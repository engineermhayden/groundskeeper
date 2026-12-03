"""Run due local maintenance in the ASGI process that owns the socket groups."""
import asyncio
import logging
from datetime import timedelta

from channels.db import database_sync_to_async
from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from core.models import ScheduledCheck
from monitoring.tasks import run_system_health_check, sync_subscriptions
from workorders.tasks import generate_due_work_orders

JOBS = {
    "workorders.generate_due_work_orders": generate_due_work_orders,
    "monitoring.sync_subscriptions": sync_subscriptions,
    "monitoring.run_system_health_check": run_system_health_check,
}
logger = logging.getLogger(__name__)


def run_due():
    due = ScheduledCheck.objects.filter(enabled=True, next_run__lte=timezone.now())
    for name in list(due.values_list("name", flat=True)):
        with transaction.atomic():
            entry = due.select_for_update(skip_locked=True).filter(name=name).first()
            if entry is None:
                continue
            now = timezone.now()
            if entry.expires and entry.expires <= now:
                entry.enabled = False
            else:
                try:
                    with transaction.atomic():
                        JOBS[entry.task]()
                except Exception:
                    logger.exception("Maintenance job failed: %s", entry.name)
                    entry.next_run = now + min(entry.interval, timedelta(seconds=60))
                else:
                    entry.next_run = now + entry.interval
                    entry.enabled = not entry.one_off
            entry.save(update_fields=["enabled", "next_run"])


async def poll(stop):
    while not stop.is_set():
        try:
            await database_sync_to_async(run_due, thread_sensitive=False)()
        except Exception:
            logger.exception("Could not poll maintenance schedules")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass


def check_setup():
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        raise RuntimeError("Unapplied migrations.")
    for name in ("css/app.css", "js/media.js", "admin/css/base.css"):
        if not (settings.STATIC_ROOT / name).is_file():
            raise RuntimeError(f"Missing collected asset: {name}")


async def lifespan(scope, receive, send):
    await receive()
    try:
        await database_sync_to_async(check_setup)()
    except Exception as exc:
        await send({"type": "lifespan.startup.failed", "message": f"Run native setup first. {exc}"})
        return
    stop = asyncio.Event()
    scheduler = asyncio.create_task(poll(stop))
    await send({"type": "lifespan.startup.complete"})
    await receive()
    stop.set()
    await scheduler
    await send({"type": "lifespan.shutdown.complete"})
