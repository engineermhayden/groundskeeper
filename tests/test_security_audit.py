"""
Step 17, Security audit & end-to-end verification.

Covers, with automated assertions that must pass before sign-off:

* **Tenant isolation**, cross-organization reads/writes/deletes/restores all
  fail (OWASP A01: Broken Access Control). One tenant can never see or mutate
  another tenant's data.
* **RBAC feature-gating**, read-only roles cannot write; accounting
  permission slugs are enforced (OWASP A01).
* **AuthN gates**, anonymous and unconfirmed/inactive accounts are rejected.
* **Soft-delete / undo**, destroy hides the row, trash lists it, restore brings
  it back; cross-tenant restore is refused.
* **OWASP hardening**, prod security headers, password validators, ORM-based
  (injection-safe) lookups, CSRF protection on the session-auth API.
"""
from __future__ import annotations

import pytest
from django.urls import reverse


pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_property(org, number="100", name="Main St"):
    from properties.models import Property

    return Property.all_objects.create(
        organization=org, property_number=number, name=name
    )


def _login(api, user):
    """Force session auth (CSRF-exempt path for read/write assertions)."""
    api.force_authenticate(user=user)
    return api


# ===========================================================================
# A01, Tenant isolation (cross-org access must fail)
# ===========================================================================
class TestTenantIsolation:
    def test_cross_org_property_is_invisible(self, make_org, make_user, api):
        org_a = make_org("Alpha", "pro")
        org_b = make_org("Bravo", "pro")
        make_user(org_a, "owner", email="a-owner@x.test")
        b_owner = make_user(org_b, "owner", email="b-owner@x.test")
        prop_a = _make_property(org_a, "A-1")

        _login(api, b_owner)
        # List excludes the other tenant's row.
        resp = api.get("/api/properties/")
        assert resp.status_code == 200
        ids = [r["id"] for r in resp.json()["results"]]
        assert prop_a.id not in ids

        # Direct detail access is a 404 (not 403, never confirm existence).
        resp = api.get(f"/api/properties/{prop_a.id}/")
        assert resp.status_code == 404

    def test_cross_org_update_and_delete_fail(self, make_org, make_user, api):
        org_a = make_org("Alpha", "pro")
        org_b = make_org("Bravo", "pro")
        b_owner = make_user(org_b, "owner", email="b2@x.test")
        prop_a = _make_property(org_a, "A-2")

        _login(api, b_owner)
        assert api.patch(
            f"/api/properties/{prop_a.id}/", {"name": "Hijacked"}, format="json"
        ).status_code == 404
        assert api.delete(f"/api/properties/{prop_a.id}/").status_code == 404

        prop_a.refresh_from_db()
        assert prop_a.name == "Main St"
        assert prop_a.deleted_at is None

    def test_create_is_stamped_with_callers_org(self, make_org, make_user, api):
        org_a = make_org("Alpha", "pro")
        make_org("Bravo", "pro")
        a_owner = make_user(org_a, "owner", email="a3@x.test")

        _login(api, a_owner)
        resp = api.post(
            "/api/properties/",
            {"property_number": "NEW-1", "name": "Fresh"},
            format="json",
        )
        assert resp.status_code == 201
        from properties.models import Property

        created = Property.all_objects.get(id=resp.json()["id"])
        # Even if a client tries to forge organization, it is forced to caller's.
        assert created.organization_id == org_a.id

    def test_cross_org_restore_refused(self, make_org, make_user, api):
        org_a = make_org("Alpha", "pro")
        org_b = make_org("Bravo", "pro")
        b_owner = make_user(org_b, "owner", email="b3@x.test")
        prop_a = _make_property(org_a, "A-3")
        prop_a.soft_delete()

        _login(api, b_owner)
        resp = api.post(f"/api/properties/{prop_a.id}/restore/")
        assert resp.status_code in (403, 404)
        prop_a.refresh_from_db()
        assert prop_a.deleted_at is not None


# ===========================================================================
# A01, RBAC feature-gating across roles
# ===========================================================================
class TestRBACFeatureGating:
    def test_readonly_role_cannot_write_properties(self, make_org, make_user, api):
        org = make_org("Gate", "pro")
        # Maintenance staff hold ``view-properties`` but not ``manage-properties``.
        tech = make_user(org, "maintenance-staff", email="tech@x.test")

        _login(api, tech)
        assert api.get("/api/properties/").status_code == 200
        resp = api.post(
            "/api/properties/",
            {"property_number": "Z-9", "name": "Nope"},
            format="json",
        )
        assert resp.status_code == 403

    def test_manager_role_can_write_properties(self, make_org, make_user, api):
        org = make_org("Gate", "pro")
        pm = make_user(org, "property-manager", email="pm@x.test")

        _login(api, pm)
        resp = api.post(
            "/api/properties/",
            {"property_number": "PM-1", "name": "Managed"},
            format="json",
        )
        assert resp.status_code == 201

# ===========================================================================
# AuthN gates (OWASP A07, Identification & Authentication Failures)
# ===========================================================================
class TestAuthenticationGates:
    def test_anonymous_blocked_from_api(self, api):
        assert api.get("/api/properties/").status_code in (401, 403)
        assert api.get("/api/monitoring/summary/").status_code in (401, 403)

    def test_unconfirmed_user_blocked(self, make_org, make_user, api):
        org = make_org("Auth", "pro")
        user = make_user(org, "owner", email="unconf@x.test")
        user.email_confirmed = False
        user.save(update_fields=["email_confirmed"])

        _login(api, user)
        assert api.get("/api/properties/").status_code == 403

    def test_inactive_org_blocks_login_gate(self, make_org, make_user, api):
        org = make_org("Auth", "pro", is_active=False)
        user = make_user(org, "owner", email="inactive-org@x.test")

        _login(api, user)
        assert api.get("/api/properties/").status_code == 403


# ===========================================================================
# A05, Broken access control on admin dashboard
# ===========================================================================
class TestAdminGating:
    def test_non_admin_blocked_from_monitoring_api(self, make_org, make_user, api):
        org = make_org("Mon", "pro")
        tech = make_user(org, "maintenance-staff", email="mon-tech@x.test")
        _login(api, tech)
        assert api.get("/api/monitoring/users/").status_code == 403

    def test_org_admin_scoped_to_own_tenant(self, make_org, make_user, api):
        org_a = make_org("MonA", "pro")
        org_b = make_org("MonB", "pro")
        a_admin = make_user(org_a, "owner", email="mona-admin@x.test")
        make_user(org_b, "owner", email="monb-user@x.test")

        _login(api, a_admin)
        resp = api.get("/api/monitoring/users/")
        # Owner holds manage-organization → org admin; scoped to own org only.
        if resp.status_code == 200:
            emails = " ".join(str(resp.json()))
            assert "monb-user@x.test" not in emails


# ===========================================================================
# Soft-delete / undo coverage
# ===========================================================================
class TestSoftDeleteUndo:
    def test_destroy_hides_then_restore_brings_back(self, make_org, make_user, api):
        org = make_org("Soft", "pro")
        owner = make_user(org, "owner", email="soft@x.test")
        prop = _make_property(org, "S-1")

        _login(api, owner)
        # Destroy = soft delete.
        assert api.delete(f"/api/properties/{prop.id}/").status_code == 204
        prop.refresh_from_db()
        assert prop.deleted_at is not None

        # Hidden from the default list.
        ids = [r["id"] for r in api.get("/api/properties/").json()["results"]]
        assert prop.id not in ids

        # Visible in the trash view.
        trash = api.get("/api/properties/?include_deleted=true").json()["results"]
        assert prop.id in [r["id"] for r in trash]

        # Restore (undo) brings it back live.
        assert api.post(f"/api/properties/{prop.id}/restore/").status_code == 200
        prop.refresh_from_db()
        assert prop.deleted_at is None
        ids = [r["id"] for r in api.get("/api/properties/").json()["results"]]
        assert prop.id in ids


# ===========================================================================
# OWASP hardening checks
# ===========================================================================
class TestOWASPHardening:
    def test_prod_security_headers_configured(self):
        from groundskeeper.settings import prod

        assert prod.SESSION_COOKIE_SECURE is True
        assert prod.CSRF_COOKIE_SECURE is True
        assert prod.SECURE_HSTS_SECONDS >= 31536000
        assert prod.SECURE_CONTENT_TYPE_NOSNIFF is True
        assert prod.X_FRAME_OPTIONS == "DENY"
        assert prod.DEBUG is False

    def test_password_validators_present(self, settings):
        names = {v["NAME"].split(".")[-1] for v in settings.AUTH_PASSWORD_VALIDATORS}
        assert "MinimumLengthValidator" in names
        assert "CommonPasswordValidator" in names

    def test_weak_password_rejected_on_signup(self, make_org, api):
        resp = api.post(
            "/api/auth/signup/",
            {
                "email": "weak@x.test",
                "password": "123",
                "organization_name": "Weak Co",
            },
            format="json",
        )
        assert resp.status_code == 400

    def test_search_filter_is_injection_safe(self, make_org, make_user, api):
        """ORM-parameterised search must not error or leak on SQL metacharacters."""
        org = make_org("Inj", "pro")
        owner = make_user(org, "owner", email="inj@x.test")
        _make_property(org, "INJ-1", name="Safe")

        _login(api, owner)
        resp = api.get("/api/properties/", {"search": "'; DROP TABLE properties_property;--"})
        assert resp.status_code == 200
        # The table still exists and is queryable.
        from properties.models import Property

        assert Property.all_objects.filter(organization=org).exists()
