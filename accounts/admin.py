"""Admin registrations for accounts."""
from __future__ import annotations

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Membership, Organization, User


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "plan_tier", "is_active", "created_at")
    list_filter = ("plan_tier", "is_active")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("email",)
    list_display = ("email", "organization", "role", "email_confirmed", "is_staff", "is_active")
    list_filter = ("is_staff", "is_superuser", "is_active", "email_confirmed", "organization", "role")
    search_fields = ("email", "first_name", "last_name", "company")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal", {"fields": ("first_name", "last_name", "phone", "title", "company")}),
        ("Tenant & role", {"fields": ("organization", "role")}),
        ("Activation", {"fields": ("email_confirmed", "email_confirmed_at")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    readonly_fields = ("email_confirmed_at",)
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "organization", "role", "password1", "password2", "is_staff", "is_superuser"),
            },
        ),
    )


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "is_primary", "created_at")
    list_filter = ("is_primary", "organization")
    search_fields = ("user__email", "organization__name")
