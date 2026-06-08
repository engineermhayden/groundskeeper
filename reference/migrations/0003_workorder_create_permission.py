"""Split work-order RBAC.

Introduces the granular ``create-work-orders`` permission and rebalances the
caretaker / vendor roles so they may *raise* work orders without holding the
broad ``manage-work-orders`` grant (which allows editing/deleting/assigning
any work order). Idempotent and reversible for existing databases; fresh
databases get the same result from ``seed_reference_data``.
"""
from django.db import migrations


CREATE_SLUG = "create-work-orders"
MANAGE_SLUG = "manage-work-orders"
VIEW_SLUG = "view-work-orders"
NARROWED_ROLES = ("caretaker", "vendor")


def apply_split(apps, schema_editor):
    Permission = apps.get_model("reference", "Permission")
    Role = apps.get_model("reference", "Role")

    create_perm, _ = Permission.objects.update_or_create(
        slug=CREATE_SLUG,
        defaults={
            "name": "Create work orders",
            "category": "work_orders",
            "is_system": True,
        },
    )
    manage_perm = Permission.objects.filter(slug=MANAGE_SLUG).first()

    for role_slug in NARROWED_ROLES:
        role = Role.objects.filter(slug=role_slug).first()
        if role is None:
            continue
        role.permissions.add(create_perm)
        if manage_perm is not None:
            role.permissions.remove(manage_perm)


def revert_split(apps, schema_editor):
    Permission = apps.get_model("reference", "Permission")
    Role = apps.get_model("reference", "Role")

    manage_perm = Permission.objects.filter(slug=MANAGE_SLUG).first()
    create_perm = Permission.objects.filter(slug=CREATE_SLUG).first()

    for role_slug in NARROWED_ROLES:
        role = Role.objects.filter(slug=role_slug).first()
        if role is None:
            continue
        if manage_perm is not None:
            role.permissions.add(manage_perm)
        if create_perm is not None:
            role.permissions.remove(create_perm)


class Migration(migrations.Migration):

    dependencies = [
        ("reference", "0002_mileagerate"),
    ]

    operations = [
        migrations.RunPython(apply_split, revert_split),
    ]
