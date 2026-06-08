"""DRF serializers for the accounts / auth API."""
from __future__ import annotations

from django.contrib.auth import authenticate, password_validation
from django.utils.text import slugify
from rest_framework import serializers

from reference.models import Role

from .models import Membership, Organization, User, validate_logo_file


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ("id", "name", "slug", "plan_tier", "is_active")
        read_only_fields = fields


class _LogoField(serializers.FileField):
    """FileField that treats an empty submission as 'clear the logo'."""

    def validate_empty_values(self, data):
        if data in ("", None):
            return (True, None)
        return super().validate_empty_values(data)


class OrganizationSettingsSerializer(serializers.ModelSerializer):
    """Tenant settings; ``name`` and ``logo`` are editable by org admins."""

    logo = _LogoField(
        write_only=True,
        required=False,
        allow_null=True,
        validators=[validate_logo_file],
    )
    logo_url = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = ("id", "name", "slug", "plan_tier", "logo", "logo_url")
        read_only_fields = ("id", "slug", "plan_tier", "logo_url")

    def get_logo_url(self, obj) -> str | None:
        if not obj.logo:
            return None
        try:
            return obj.logo.url
        except Exception:  # pragma: no cover - storage misconfiguration
            return None

    def validate_name(self, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise serializers.ValidationError("Organization name can't be blank.")
        return value


class UserSerializer(serializers.ModelSerializer):
    """Read-only representation of the authenticated user."""

    organization = OrganizationSerializer(read_only=True)
    role = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id", "email", "first_name", "last_name", "phone", "title",
            "company", "organization", "role", "permissions", "is_staff",
            "is_superuser", "email_confirmed",
        )
        read_only_fields = fields

    def get_permissions(self, obj) -> list[str]:
        if obj.is_superuser:
            return ["*"]
        return sorted(obj.get_permission_slugs())


class SignupSerializer(serializers.Serializer):
    """Create a new tenant + its first (admin) user, pending email confirmation."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    first_name = serializers.CharField(required=False, allow_blank=True, default="")
    last_name = serializers.CharField(required=False, allow_blank=True, default="")
    organization_name = serializers.CharField(max_length=255)
    phone = serializers.CharField(required=False, allow_blank=True, default="")
    title = serializers.CharField(required=False, allow_blank=True, default="")
    company = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_email(self, value):
        value = User.objects.normalize_email(value)
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def _unique_slug(self, name: str) -> str:
        base = slugify(name) or "org"
        slug, i = base, 1
        while Organization.objects.filter(slug=slug).exists():
            i += 1
            slug = f"{base}-{i}"
        return slug

    def create(self, validated_data):
        org = Organization.objects.create(
            name=validated_data["organization_name"],
            slug=self._unique_slug(validated_data["organization_name"]),
            plan_tier=Organization.PlanTier.FREE,
            is_active=True,
        )
        # First user of a new tenant gets the owner role when it is seeded.
        owner_role = Role.objects.filter(slug="owner").first()
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            organization=org,
            role=owner_role,
            first_name=validated_data.get("first_name", ""),
            last_name=validated_data.get("last_name", ""),
            phone=validated_data.get("phone", ""),
            title=validated_data.get("title", ""),
            company=validated_data.get("company", ""),
            is_active=True,
            email_confirmed=False,
        )
        Membership.objects.get_or_create(
            user=user, organization=org, defaults={"is_primary": True}
        )
        return user


class OrgUserSerializer(serializers.ModelSerializer):
    """Read representation of a member of the caller's organization."""

    role = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    role_name = serializers.CharField(source="role.name", read_only=True, default="")
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id", "email", "first_name", "last_name", "full_name", "phone",
            "title", "company", "role", "role_name", "is_active",
            "email_confirmed",
        )
        read_only_fields = fields

    def get_full_name(self, obj) -> str:
        return (obj.get_full_name() or "").strip() or obj.email


class OrgUserCreateSerializer(serializers.Serializer):
    """Create a new member in the caller's organization with a chosen role.

    Used by org admins (CFO/Owner/General Manager — the ``manage-users``
    permission). The new account is created active and email-confirmed with an
    admin-supplied temporary password so the member can sign in immediately and
    change it from their profile.
    """

    email = serializers.EmailField()
    password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    role = serializers.SlugField()
    first_name = serializers.CharField(required=False, allow_blank=True, default="")
    last_name = serializers.CharField(required=False, allow_blank=True, default="")
    phone = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=32
    )
    title = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=120
    )
    company = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=255
    )

    def validate_email(self, value):
        value = User.objects.normalize_email(value)
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )
        return value

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def validate_role(self, value):
        role = Role.objects.filter(
            slug=value, is_active=True, deleted_at__isnull=True
        ).first()
        if role is None:
            raise serializers.ValidationError("Select a valid role.")
        return role

    def create(self, validated_data):
        organization = self.context["organization"]
        role = validated_data["role"]
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            organization=organization,
            role=role,
            first_name=validated_data.get("first_name", ""),
            last_name=validated_data.get("last_name", ""),
            phone=validated_data.get("phone", ""),
            title=validated_data.get("title", ""),
            company=validated_data.get("company", ""),
            is_active=True,
            email_confirmed=True,
        )
        Membership.objects.get_or_create(
            user=user, organization=organization, defaults={"is_primary": True}
        )
        return user


class LoginSerializer(serializers.Serializer):
    """Authenticate, then gate on confirmed email + active organization."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate(self, attrs):
        request = self.context.get("request")
        email = User.objects.normalize_email(attrs["email"])
        user = authenticate(request, username=email, password=attrs["password"])
        if user is None:
            raise serializers.ValidationError("Invalid email or password.")
        if not user.is_active:
            raise serializers.ValidationError("This account has been disabled.")
        if not user.email_confirmed:
            raise serializers.ValidationError(
                "Please confirm your email address before signing in.",
                code="email_unconfirmed",
            )
        if not user.has_active_organization:
            raise serializers.ValidationError(
                "Your organization is not active. Contact your administrator.",
                code="org_inactive",
            )
        attrs["user"] = user
        return attrs


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Self-service edits the signed-in user may make to their own profile."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "phone", "title", "company")


class PasswordChangeSerializer(serializers.Serializer):
    """Change the signed-in user's password after confirming the current one."""

    current_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    new_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Your current password is incorrect.")
        return value

    def validate_new_password(self, value):
        password_validation.validate_password(value, self.context["request"].user)
        return value


class ResendActivationSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate_new_password(self, value):
        password_validation.validate_password(value)
        return value
