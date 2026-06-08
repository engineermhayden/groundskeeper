"""
Celery tasks for recurring maintenance (Step 8).

``generate_due_work_orders`` is run on a cadence by Celery Beat. It walks every
active ``RecurringMaintenanceSchedule`` whose ``next_run_at`` (minus its lead
time) has arrived, spawns a fresh ``WorkOrder`` from the schedule template, and
advances the schedule's ``next_run_at`` to the following occurrence.
"""
from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.utils import timezone


def _default_status():
    from reference.models import WorkOrderStatus

    return (
        WorkOrderStatus.objects.filter(is_default=True, is_active=True).first()
        or WorkOrderStatus.objects.filter(is_active=True).first()
    )


def _default_priority():
    from reference.models import WorkOrderPriority

    return (
        WorkOrderPriority.objects.filter(is_default=True, is_active=True).first()
        or WorkOrderPriority.objects.filter(is_active=True).first()
    )


def generate_from_schedule(schedule, *, advance=True):
    """
    Create one ``WorkOrder`` from a schedule template.

    When ``advance`` is True the schedule's ``next_run_at`` is moved forward and
    bookkeeping fields updated (used by the Beat job). When False, a one-off run
    is produced without disturbing the cadence (used by the "Run now" action).
    """
    from .models import WorkOrder

    status = _default_status()
    priority = schedule.priority or _default_priority()
    if status is None or priority is None:
        return None

    work_order = WorkOrder.objects.create(
        organization_id=schedule.organization_id,
        title=schedule.name,
        description=schedule.description,
        property_id=schedule.property_id,
        unit_id=schedule.unit_id,
        status=status,
        priority=priority,
        category=schedule.category,
        assignee=schedule.default_assignee,
        vendor=schedule.default_vendor,
        source=WorkOrder.Source.RECURRING,
        recurring_schedule=schedule,
        scheduled_for=schedule.next_run_at,
        due_at=schedule.next_run_at,
    )
    work_order.assign_number()
    work_order.save(update_fields=["number"])

    if advance:
        schedule.last_run_at = timezone.now()
        schedule.next_run_at = schedule.compute_next_run(
            base=schedule.next_run_at
        )
        schedule.generated_count = (schedule.generated_count or 0) + 1
        schedule.save(
            update_fields=[
                "last_run_at",
                "next_run_at",
                "generated_count",
                "updated_at",
            ]
        )
    else:
        schedule.generated_count = (schedule.generated_count or 0) + 1
        schedule.save(update_fields=["generated_count", "updated_at"])

    return work_order


@shared_task(name="workorders.generate_due_work_orders")
def generate_due_work_orders():
    """Beat entrypoint: generate work orders for every due schedule."""
    from .models import RecurringMaintenanceSchedule

    now = timezone.now()
    generated = 0
    # global_objects spans all tenants, the periodic job is not request-scoped.
    schedules = RecurringMaintenanceSchedule.global_objects.filter(
        is_active=True
    ).select_related("property", "category", "priority")
    for schedule in schedules:
        due_at = schedule.next_run_at - timedelta(days=schedule.lead_time_days or 0)
        if due_at <= now:
            if generate_from_schedule(schedule, advance=True) is not None:
                generated += 1
    return {"generated": generated}
