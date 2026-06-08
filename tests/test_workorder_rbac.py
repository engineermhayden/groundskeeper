"""
RBAC for the work-order create/assign split.

Caretakers and vendors may *raise* (create) work orders and edit/delete the
ones they raised, but they may not touch work orders raised by others and may
never assign an owner/vendor (assignment is management-only). Management roles
keep full control.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.django_db

WO_URL = "/api/work-orders/"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_property(org, number="WO-P", name="Site"):
    from properties.models import Property

    return Property.all_objects.create(
        organization=org, property_number=number, name=name
    )


def _assign(user, prop):
    """Give a scoped user (caretaker/vendor) access to a property."""
    from properties.models import PropertyAssignment

    return PropertyAssignment.all_objects.create(
        organization=prop.organization, user=user, property=prop, is_active=True
    )


def _default_refs():
    from reference.models import WorkOrderPriority, WorkOrderStatus

    status = (
        WorkOrderStatus.objects.filter(is_default=True).first()
        or WorkOrderStatus.objects.first()
    )
    priority = (
        WorkOrderPriority.objects.filter(is_default=True).first()
        or WorkOrderPriority.objects.first()
    )
    return status, priority


def _make_wo(org, prop, requested_by, title="Leaky tap", assignee=None):
    from workorders.models import WorkOrder

    status, priority = _default_refs()
    wo = WorkOrder.all_objects.create(
        organization=org,
        property=prop,
        title=title,
        status=status,
        priority=priority,
        requested_by=requested_by,
        assignee=assignee,
    )
    wo.assign_number()
    wo.save(update_fields=["number"])
    return wo


def _login(api, user):
    api.force_authenticate(user=user)
    return api


# ===========================================================================
# Seed expectations
# ===========================================================================
class TestSeededGrants:
    @pytest.mark.parametrize("role_slug", ["caretaker", "vendor"])
    def test_create_role_has_create_not_manage(self, seeded, role_slug):
        from reference.models import Role

        role = Role.objects.get(slug=role_slug)
        slugs = set(role.permissions.values_list("slug", flat=True))
        assert "create-work-orders" in slugs
        assert "view-work-orders" in slugs
        assert "manage-work-orders" not in slugs

    @pytest.mark.parametrize("role_slug", ["maintenance-staff", "property-manager"])
    def test_manager_roles_keep_manage(self, seeded, role_slug):
        from reference.models import Role

        role = Role.objects.get(slug=role_slug)
        slugs = set(role.permissions.values_list("slug", flat=True))
        assert "manage-work-orders" in slugs


# ===========================================================================
# Creating (raising) work orders
# ===========================================================================
class TestCreate:
    def test_caretaker_can_raise_work_order(self, make_org, make_user, api):
        org = make_org()
        caretaker = make_user(org, role_slug="caretaker")
        prop = _make_property(org)
        _assign(caretaker, prop)
        _login(api, caretaker)

        res = api.post(
            WO_URL, {"title": "Broken light", "property": prop.id}, format="json"
        )

        assert res.status_code == 201, res.content
        assert res.data["requested_by"] == caretaker.id

    def test_vendor_can_raise_work_order(self, make_org, make_user, api):
        org = make_org()
        vendor = make_user(org, role_slug="vendor")
        prop = _make_property(org)
        _assign(vendor, prop)
        _login(api, vendor)

        res = api.post(
            WO_URL, {"title": "Repaint", "property": prop.id}, format="json"
        )

        assert res.status_code == 201, res.content

    def test_caretaker_cannot_self_assign_on_create(self, make_org, make_user, api):
        org = make_org()
        caretaker = make_user(org, role_slug="caretaker")
        staff = make_user(org, role_slug="maintenance-staff")
        prop = _make_property(org)
        _assign(caretaker, prop)
        _login(api, caretaker)

        res = api.post(
            WO_URL,
            {"title": "Clogged drain", "property": prop.id, "assignee": staff.id},
            format="json",
        )

        assert res.status_code == 201, res.content
        # Assignment is silently stripped, the work order is raised unassigned.
        assert res.data["assignee"] is None

    def test_manager_can_assign_on_create(self, make_org, make_user, api):
        org = make_org()
        manager = make_user(org, role_slug="property-manager")
        staff = make_user(org, role_slug="maintenance-staff")
        prop = _make_property(org)
        _login(api, manager)

        res = api.post(
            WO_URL,
            {"title": "HVAC", "property": prop.id, "assignee": staff.id},
            format="json",
        )

        assert res.status_code == 201, res.content
        assert res.data["assignee"] == staff.id


# ===========================================================================
# Ownership-scoped edit / delete
# ===========================================================================
class TestObjectAccess:
    def test_caretaker_can_read_others_work_order(self, make_org, make_user, api):
        org = make_org()
        owner = make_user(org, role_slug="owner")
        caretaker = make_user(org, role_slug="caretaker")
        prop = _make_property(org)
        wo = _make_wo(org, prop, requested_by=owner)
        _login(api, caretaker)

        res = api.get(f"{WO_URL}{wo.id}/")

        assert res.status_code == 200

    def test_caretaker_cannot_edit_others_work_order(self, make_org, make_user, api):
        org = make_org()
        owner = make_user(org, role_slug="owner")
        caretaker = make_user(org, role_slug="caretaker")
        prop = _make_property(org)
        wo = _make_wo(org, prop, requested_by=owner)
        _login(api, caretaker)

        res = api.patch(f"{WO_URL}{wo.id}/", {"title": "Hijack"}, format="json")

        assert res.status_code == 403

    def test_caretaker_cannot_delete_others_work_order(self, make_org, make_user, api):
        org = make_org()
        owner = make_user(org, role_slug="owner")
        caretaker = make_user(org, role_slug="caretaker")
        prop = _make_property(org)
        wo = _make_wo(org, prop, requested_by=owner)
        _login(api, caretaker)

        res = api.delete(f"{WO_URL}{wo.id}/")

        assert res.status_code == 403

    def test_caretaker_can_edit_own_work_order(self, make_org, make_user, api):
        org = make_org()
        caretaker = make_user(org, role_slug="caretaker")
        prop = _make_property(org)
        _assign(caretaker, prop)
        wo = _make_wo(org, prop, requested_by=caretaker)
        _login(api, caretaker)

        res = api.patch(f"{WO_URL}{wo.id}/", {"title": "Updated"}, format="json")

        assert res.status_code == 200, res.content
        assert res.data["title"] == "Updated"

    def test_caretaker_can_delete_own_work_order(self, make_org, make_user, api):
        org = make_org()
        caretaker = make_user(org, role_slug="caretaker")
        prop = _make_property(org)
        wo = _make_wo(org, prop, requested_by=caretaker)
        _login(api, caretaker)

        res = api.delete(f"{WO_URL}{wo.id}/")

        assert res.status_code == 204

    def test_caretaker_cannot_assign_when_editing_own(self, make_org, make_user, api):
        org = make_org()
        caretaker = make_user(org, role_slug="caretaker")
        staff = make_user(org, role_slug="maintenance-staff")
        prop = _make_property(org)
        _assign(caretaker, prop)
        wo = _make_wo(org, prop, requested_by=caretaker)
        _login(api, caretaker)

        res = api.patch(
            f"{WO_URL}{wo.id}/", {"assignee": staff.id}, format="json"
        )

        assert res.status_code == 200, res.content
        # Assignment change is ignored, the work order stays unassigned.
        assert res.data["assignee"] is None

    def test_manager_can_edit_any_work_order(self, make_org, make_user, api):
        org = make_org()
        caretaker = make_user(org, role_slug="caretaker")
        manager = make_user(org, role_slug="property-manager")
        staff = make_user(org, role_slug="maintenance-staff")
        prop = _make_property(org)
        wo = _make_wo(org, prop, requested_by=caretaker)
        _login(api, manager)

        res = api.patch(
            f"{WO_URL}{wo.id}/", {"assignee": staff.id}, format="json"
        )

        assert res.status_code == 200, res.content
        assert res.data["assignee"] == staff.id
