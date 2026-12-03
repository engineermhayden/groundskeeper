"""Core middleware for Groundskeeper™."""
from __future__ import annotations

from django.conf import settings
from django.utils.cache import add_never_cache_headers

from core.tenancy import clear_current_organization, set_current_organization


class NoCacheHTMLMiddleware:
    """
    Prevent browsers/proxies from caching HTML documents.

    SPA-style apps must always fetch fresh HTML shells so deploys take effect
    immediately. Static assets (hashed by WhiteNoise) keep their own long-lived
    cache headers and are unaffected.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        content_type = response.get("Content-Type", "")
        if content_type.startswith("text/html"):
            add_never_cache_headers(response)
            if settings.OFFLINE:
                response.setdefault("Content-Security-Policy", (
                    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                    "connect-src 'self' ws://127.0.0.1:8080 ws://localhost:8080; "
                    "object-src 'none'; base-uri 'self'; form-action 'self'"
                ))
        return response


class CurrentTenantMiddleware:
    """
    Bind the authenticated user's organization as the active tenant.

    Must run after ``AuthenticationMiddleware``. Tenant-scoped managers read the
    bound organization to automatically isolate querysets, and the value is also
    exposed as ``request.organization`` for view-level convenience. The binding
    is always cleared after the response so thread-local state never leaks
    between requests served by the same worker.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        organization = None
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            organization = getattr(user, "organization", None)

        request.organization = organization
        set_current_organization(organization)
        try:
            response = self.get_response(request)
        finally:
            clear_current_organization()
        return response
