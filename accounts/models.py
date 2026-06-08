"""
Multi-tenant accounts: tenants, RBAC, and the custom user.

Defines the tenant (`Organization`), the editable-role custom `User`
(email login, role FK to the dynamic `reference.Role`, profile fields, and
email-confirmation state), and `Membership`. RBAC permission checks are
resolved through the user's role and the dynamic `reference.Permission` table;
no permission slugs are hard-coded in business logic.
"""
from __future__ import annotations

import os

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.models import SoftDeleteModel, TimeStampedModel

from .managers import UserManager


def org_logo_upload_to(instance: "Organization", filename: str) -> str:
    """Tenant-scoped storage path for an organization's brand logo."""
    return f"org-logos/{instance.pk or 'new'}/{filename}"


# Logos may be raster images or vector SVGs. ImageField/Pillow rejects SVG, so
# the field is a plain FileField guarded by this validator instead.
ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


def validate_logo_file(file) -> None:
    """Accept common raster images plus (script-free) SVGs."""
    ext = os.path.splitext(getattr(file, "name", "") or "")[1].lower()
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        raise ValidationError(
            "Unsupported image type. Use a PNG, JPG, GIF, WEBP or SVG file."
        )
    if ext == ".svg":
        file.seek(0)
        content = file.read()
        file.seek(0)
        if isinstance(content, bytes):
            content = content.decode("utf-8", "ignore")
        lowered = content.lower()
        if "<svg" not in lowered:
            raise ValidationError("That file doesn't look like a valid SVG image.")
        # Block active content; logos are decorative and never need scripting.
        if "<script" in lowered or "javascript:" in lowered or "onload=" in lowered:
            raise ValidationError("SVG files containing scripts aren't allowed.")
        return
    # Raster image: validate the bytes really decode as an image.
    from PIL import Image

    file.seek(0)
    try:
        Image.open(file).verify()
    except Exception as exc:  # noqa: BLE001 - any decode failure means invalid
        raise ValidationError(
            "Upload a valid image. The file was not an image or was corrupted."
        ) from exc
    finally:
        file.seek(0)


class Organization(SoftDeleteModel):
    """A tenant. All user data is owned by exactly one Organization."""

    class PlanTier(models.TextChoices):
        FREE = "free", "Free"
        PRO = "pro", "Pro"
        PREMIUM = "premium", "Premium"
        ENTERPRISE = "enterprise", "Enterprise"

    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=120, unique=True)
    plan_tier = models.CharField(
        max_length=20, choices=PlanTier.choices, default=PlanTier.FREE
    )
    is_active = models.BooleanField(default=True)

    # Optional tenant brand logo shown in the app header (Step 18). FileField
    # (not ImageField) so vector SVG logos are allowed; see validate_logo_file.
    logo = models.FileField(
        upload_to=org_logo_upload_to,
        blank=True,
        null=True,
        validators=[validate_logo_file],
    )

    # Stripe linkage (wired in Step 5).
    stripe_customer_id = models.CharField(max_length=255, blank=True)
    stripe_subscription_id = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class User(AbstractUser):
    """Email-login user belonging to a single Organization tenant."""

    username = None
    email = models.EmailField("email address", unique=True)

    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="users",
    )

    # Editable RBAC role pulled from the dynamic reference-data table.
    role = models.ForeignKey(
        "reference.Role",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="users",
    )

    phone = models.CharField(max_length=32, blank=True)
    title = models.CharField(max_length=120, blank=True)
    company = models.CharField(max_length=255, blank=True)

    # Email-confirmed signup: accounts stay unactivated until the user clicks
    # the activation link. Login is gated on this flag.
    email_confirmed = models.BooleanField(default=False)
    email_confirmed_at = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    def __str__(self) -> str:
        return self.email

    # -- Activation ---------------------------------------------------------
    def confirm_email(self) -> None:
        """Mark the account's email as confirmed (idempotent)."""
        if not self.email_confirmed:
            self.email_confirmed = True
            self.email_confirmed_at = timezone.now()
            self.save(update_fields=["email_confirmed", "email_confirmed_at"])

    @property
    def has_active_organization(self) -> bool:
        """True when the user belongs to an enabled tenant."""
        return bool(
            self.organization_id is not None
            and self.organization is not None
            and self.organization.is_active
        )

    @property
    def can_log_in(self) -> bool:
        """Login is gated on an active account, confirmed email, active org."""
        return bool(
            self.is_active and self.email_confirmed and self.has_active_organization
        )

    # -- RBAC ---------------------------------------------------------------
    def get_permission_slugs(self) -> set[str]:
        """Resolve the user's active permission slugs via their role."""
        if self.role_id is None:
            return set()
        return set(
            self.role.permissions.filter(is_active=True, deleted_at__isnull=True)
            .values_list("slug", flat=True)
        )

    def has_role_permission(self, slug: str) -> bool:
        """Superusers bypass RBAC; everyone else is checked against their role."""
        if self.is_superuser:
            return True
        return slug in self.get_permission_slugs()

    @property
    def is_org_admin(self) -> bool:
        """Org-level admin: superuser, staff, or holds the manage-organization perm."""
        if self.is_superuser or self.is_staff:
            return True
        return self.has_role_permission("manage-organization")


class Membership(TimeStampedModel):
    """Associates a user with an organization (supports multi-org later)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    is_primary = models.BooleanField(default=True)

    class Meta:
        unique_together = ("user", "organization")

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization}"
