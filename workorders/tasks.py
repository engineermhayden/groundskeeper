"""Generate scheduled maintenance work orders."""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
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


@transaction.atomic
def generate_from_schedule(schedule, *, advance=True):
    """
    Create one ``WorkOrder`` from a schedule template.

    When ``advance`` is True the schedule's ``next_run_at`` is moved forward and
    bookkeeping fields updated (used by the periodic job). When False, a one-off run
    is produced without disturbing the cadence (used by the "Run now" action).
    """
    from .models import RecurringMaintenanceSchedule, WorkOrder

    schedule = RecurringMaintenanceSchedule.global_objects.select_for_update().get(pk=schedule.pk)
    due_at = schedule.next_run_at - timedelta(days=schedule.lead_time_days)
    if advance and (not schedule.is_active or due_at > timezone.now()):
        return None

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


def generate_due_work_orders():
    """Generate work orders for every due schedule."""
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
