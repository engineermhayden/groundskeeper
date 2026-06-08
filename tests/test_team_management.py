"""
Tests for org-admin user provisioning (CFO / Owner / General Manager).

Covers the ``/api/auth/users/`` endpoint: who may add members, that created
accounts land in the admin's own organization with the chosen role + profile
(including phone), and that the new member can sign in immediately.
"""
from __future__ import annotations

import pytest

from accounts.models import User


@pytest.mark.django_db
class TestTeamUserManagement:
    URL = "/api/auth/users/"

    def _payload(self, **over):
        data = {
            "email": "newhire@tenant.test",
            "password": "Sup3rSecret!42",
            "role": "property-manager",
            "first_name": "Pat",
            "last_name": "Jones",
            "phone": "+1-555-0100",
            "title": "Site Manager",
        }
        data.update(over)
        return data

    @pytest.mark.parametrize("admin_role", ["owner", "cfo", "general-manager"])
    def test_org_admins_can_add_member(self, make_org, make_user, api, admin_role):
        org = make_org()
        admin = make_user(org, admin_role, email=f"{admin_role}@t.test")
        api.force_authenticate(admin)

        res = api.post(self.URL, self._payload(), format="json")

        assert res.status_code == 201, res.content
        created = User.objects.get(email="newhire@tenant.test")
        assert created.organization_id == org.id
        assert created.role.slug == "property-manager"
        assert created.phone == "+1-555-0100"
        assert created.title == "Site Manager"
        assert created.is_active and created.email_confirmed
        # The temporary password works for an immediate sign-in.
        assert created.check_password("Sup3rSecret!42")

    def test_non_admin_role_is_forbidden(self, make_org, make_user, api):
        org = make_org()
        staff = make_user(org, "maintenance-staff", email="ms@t.test")
        api.force_authenticate(staff)

        res = api.post(self.URL, self._payload(), format="json")

        assert res.status_code == 403
        assert not User.objects.filter(email="newhire@tenant.test").exists()

    def test_anonymous_is_rejected(self, make_org, api):
        make_org()
        res = api.post(self.URL, self._payload(), format="json")
        assert res.status_code in (401, 403)

    def test_member_is_scoped_to_admin_org(self, make_org, make_user, api):
        org_a = make_org(name="A")
        make_org(name="B")  # a second tenant the admin must not be able to target
        admin = make_user(org_a, "owner", email="owner-a@t.test")
        api.force_authenticate(admin)

        res = api.post(self.URL, self._payload(), format="json")

        assert res.status_code == 201
        created = User.objects.get(email="newhire@tenant.test")
        # Org is taken from the caller, never from the request body.
        assert created.organization_id == org_a.id

    def test_duplicate_email_rejected(self, make_org, make_user, api):
        org = make_org()
        admin = make_user(org, "owner", email="owner@t.test")
        make_user(org, "vendor", email="taken@t.test")
        api.force_authenticate(admin)

        res = api.post(self.URL, self._payload(email="taken@t.test"), format="json")

        assert res.status_code == 400
        assert "email" in res.json()

    def test_invalid_role_rejected(self, make_org, make_user, api):
        org = make_org()
        admin = make_user(org, "owner", email="owner@t.test")
        api.force_authenticate(admin)

        res = api.post(self.URL, self._payload(role="not-a-role"), format="json")

        assert res.status_code == 400
        assert "role" in res.json()

    def test_list_returns_only_own_org_members(self, make_org, make_user, api):
        org_a = make_org(name="A")
        org_b = make_org(name="B")
        admin = make_user(org_a, "owner", email="owner-a@t.test")
        make_user(org_a, "vendor", email="mate@t.test")
        make_user(org_b, "owner", email="other@t.test")
        api.force_authenticate(admin)

        res = api.get(self.URL)

        assert res.status_code == 200
        emails = {row["email"] for row in res.json()}
        assert emails == {"owner-a@t.test", "mate@t.test"}
