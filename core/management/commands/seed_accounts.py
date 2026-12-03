"""
Idempotently seed the platform admin, the anchor Enterprise tenant, and demo
users with RBAC roles + memberships.

Provisions:
* **Costello Property Management** as the seeded Enterprise organization.
* The platform superuser (from env), email-confirmed and owner-roled.
* Two demo users (a Property Manager and a Maintenance Staff member),
  email-confirmed, role-assigned, and with primary memberships.

Re-running never duplicates rows or resets existing data; it only fills in any
missing linkage (organization, role, membership, confirmation state).

Invoked by workstation setup, after
``seed_reference_data`` (which creates the roles this command references).
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Membership, Organization, User
from reference.models import Role

# (email, password, first, last, title, role_slug)
DEMO_USERS = [
    (
        "manager@costello.test",
        settings.DEMO_MANAGER_PASSWORD,
        "Dana",
        "Reyes",
        "Property Manager",
        "property-manager",
    ),
    (
        "tech@costello.test",
        settings.DEMO_TECH_PASSWORD,
        "Marcus",
        "Bell",
        "Maintenance Technician",
        "maintenance-staff",
    ),
]


class Command(BaseCommand):
    help = (
        "Idempotently seed the admin superuser, the Costello Enterprise tenant, "
        "and demo users with RBAC roles + memberships."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        org, created = Organization.objects.get_or_create(
            slug="costello",
            defaults={
                "name": "Costello Property Management",
                "plan_tier": Organization.PlanTier.ENTERPRISE,
                "is_active": True,
            },
        )
        if created:
            self.stdout.write(self.style.SUCCESS("Created tenant: Costello Property Management"))
        else:
            self.stdout.write("Tenant already present: Costello Property Management")

        owner_role = Role.objects.filter(slug="owner").first()

        # --- Platform superuser ------------------------------------------
        email = settings.DJANGO_SUPERUSER_EMAIL
        password = settings.DJANGO_SUPERUSER_PASSWORD

        admin = User.objects.filter(email__iexact=email).first()
        if admin is None:
            if not password:
                raise CommandError("Run native setup to initialize the admin password.")
            admin = User.objects.create_superuser(
                email=email,
                password=password,
                organization=org,
                role=owner_role,
                email_confirmed=True,
                email_confirmed_at=timezone.now(),
            )
            self.stdout.write(self.style.SUCCESS(f"Created superuser: {email}"))
        else:
            updates = []
            if admin.organization_id is None:
                admin.organization = org
                updates.append("organization")
            if admin.role_id is None and owner_role is not None:
                admin.role = owner_role
                updates.append("role")
            if not admin.email_confirmed:
                admin.email_confirmed = True
                admin.email_confirmed_at = timezone.now()
                updates += ["email_confirmed", "email_confirmed_at"]
            if updates:
                admin.save(update_fields=updates)
            self.stdout.write(f"Superuser already present: {email}")

        self._ensure_membership(admin, org)

        # --- Demo users ---------------------------------------------------
        for email, password, first, last, title, role_slug in DEMO_USERS:
            role = Role.objects.filter(slug=role_slug).first()
            user = User.objects.filter(email__iexact=email).first()
            if user is None:
                if not password:
                    raise CommandError("Run native setup to initialize demo passwords.")
                user = User.objects.create_user(
                    email=email,
                    password=password,
                    organization=org,
                    role=role,
                    first_name=first,
                    last_name=last,
                    title=title,
                    company=org.name,
                    is_active=True,
                    email_confirmed=True,
                    email_confirmed_at=timezone.now(),
                )
                self.stdout.write(self.style.SUCCESS(f"Created demo user: {email} ({role_slug})"))
            else:
                updates = []
                if user.organization_id is None:
                    user.organization = org
                    updates.append("organization")
                if user.role_id is None and role is not None:
                    user.role = role
                    updates.append("role")
                if not user.email_confirmed:
                    user.email_confirmed = True
                    user.email_confirmed_at = timezone.now()
                    updates += ["email_confirmed", "email_confirmed_at"]
                if updates:
                    user.save(update_fields=updates)
                self.stdout.write(f"Demo user already present: {email}")

            self._ensure_membership(user, org)

        self.stdout.write(self.style.SUCCESS("seed_accounts: done."))

    @staticmethod
    def _ensure_membership(user, org) -> None:
        Membership.objects.get_or_create(
            user=user, organization=org, defaults={"is_primary": True}
        )
