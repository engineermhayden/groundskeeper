"""
Thread-local current-tenant store for queryset-scoped multi-tenancy.

`CurrentTenantMiddleware` populates this from the authenticated user's
organization at the start of each request and clears it at the end. Tenant
scoped managers (`core.models.TenantManager`) read it to automatically filter
querysets to the active organization, giving us defence-in-depth tenant
isolation without every callsite having to remember to filter by `organization`.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

_state = threading.local()


def set_current_organization(organization) -> None:
    _state.organization = organization


def get_current_organization():
    return getattr(_state, "organization", None)


def clear_current_organization() -> None:
    _state.organization = None


@contextmanager
def scope_to_organization(organization):
    """Temporarily bind the current tenant (useful in scheduled jobs / tests)."""
    previous = get_current_organization()
    set_current_organization(organization)
    try:
        yield
    finally:
        set_current_organization(previous)
