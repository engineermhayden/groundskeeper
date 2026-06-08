"""
Object-level RBAC for work orders.

Work-order access is intentionally finer-grained than the generic
``HasRolePermission`` class allows:

* ``view-work-orders``   -> read any work order in the tenant.
* ``create-work-orders`` -> raise (POST) a new work order, and edit/delete the
  ones you raised yourself. You may **not** touch work orders raised by others,
  and you may **not** assign an owner/vendor (assignment is management-only).
* ``manage-work-orders`` -> full control: edit/delete/assign any work order.
* ``approve-work-orders`` -> additionally approve/reject (enforced in the view).

Anyone who only created a work order can do nothing more than read it once it
has left their hands; the moment they lack ``manage-work-orders`` they are
restricted to the rows where they are ``requested_by``.
"""
from __future__ import annotations

from rest_framework import permissions

VIEW = "view-work-orders"
CREATE = "create-work-orders"
MANAGE = "manage-work-orders"

# Detail actions that mutate an existing work order and therefore require
# either management rights or ownership of that specific row.
OWNER_OR_MANAGER_ACTIONS = {
    "update",
    "partial_update",
    "destroy",
    "set_status",
}

# Detail actions reserved for management regardless of ownership.
MANAGER_ONLY_ACTIONS = {"restore"}


class WorkOrderAccessPermission(permissions.BasePermission):
    """Collection- and object-level RBAC for the work-order viewset."""

    message = "You do not have permission to perform this action on work orders."

    @staticmethod
    def _has(user, slug: str) -> bool:
        return bool(
            hasattr(user, "has_role_permission") and user.has_role_permission(slug)
        )

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        if user.is_superuser:
            return True

        can_view = self._has(user, VIEW)
        can_create = self._has(user, CREATE)
        can_manage = self._has(user, MANAGE)

        # A foothold on the resource is required for everything.
        if not (can_view or can_create or can_manage):
            return False

        action = getattr(view, "action", None)

        if request.method in permissions.SAFE_METHODS:
            return can_view or can_create or can_manage

        if action == "create":
            return can_create or can_manage

        if action in MANAGER_ONLY_ACTIONS:
            return can_manage

        # Remaining detail writes (update/destroy/set_status/approve/...) are
        # refined per-object in ``has_object_permission``; a manager or a
        # creator is allowed past this gate.
        return can_manage or can_create

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if user and user.is_superuser:
            return True
        if request.method in permissions.SAFE_METHODS:
            return True
        if self._has(user, MANAGE):
            return True

        action = getattr(view, "action", None)
        if action in OWNER_OR_MANAGER_ACTIONS:
            return self._has(user, CREATE) and obj.requested_by_id == getattr(
                user, "id", None
            )

        # Non-edit detail actions (commenting, approve/reject) carry their own
        # internal checks; allow any viewer through here.
        return True
