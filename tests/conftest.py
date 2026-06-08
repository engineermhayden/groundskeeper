"""
Shared pytest fixtures for the Step 17 security audit & E2E verification suite.

Reference data (roles, permissions, plans, statuses) is seeded once per test
session so RBAC slugs resolve exactly as they do in production. Tenant/user
factories build isolated organizations with role-assigned, email-confirmed
users for cross-tenant and feature-gating assertions.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """Seed the dynamic reference data + plans once for the whole test DB."""
    with django_db_blocker.unblock():
        call_command("seed_reference_data")


@pytest.fixture
def seeded(db):
    """Marker fixture: a DB with reference data seeded (via session setup)."""
    return True


def _role(slug):
    from reference.models import Role

    return Role.objects.filter(slug=slug).first()


@pytest.fixture
def make_org(db):
    """Factory: create an Organization tenant on a given plan tier."""
    from accounts.models import Organization

    _counter = {"n": 0}

    def _make(name="Org", plan_tier="pro", is_active=True):
        _counter["n"] += 1
        slug = f"{name.lower().replace(' ', '-')}-{_counter['n']}"
        return Organization.objects.create(
            name=f"{name} {_counter['n']}",
            slug=slug,
            plan_tier=plan_tier,
            is_active=is_active,
        )

    return _make


@pytest.fixture
def make_user(db):
    """Factory: create an email-confirmed user with a role in an org."""
    from accounts.models import Membership
    from accounts.models import User

    _counter = {"n": 0}

    def _make(org, role_slug="owner", email=None, is_active=True, **extra):
        _counter["n"] += 1
        email = email or f"user{_counter['n']}@tenant{org.id}.test"
        user = User.objects.create_user(
            email=email,
            password="Sup3rSecret!42",
            organization=org,
            email_confirmed=True,
            is_active=is_active,
            **extra,
        )
        role = _role(role_slug)
        if role is not None:
            user.role = role
            user.save(update_fields=["role"])
        Membership.objects.get_or_create(user=user, organization=org)
        return user

    return _make


@pytest.fixture
def api():
    """A DRF APIClient (session auth via force_authenticate or login)."""
    from rest_framework.test import APIClient

    return APIClient()
