"""URL routing for the property portfolio API (`/api/properties/`)."""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

app_name = "properties"

router = DefaultRouter()
router.register("properties", views.PropertyViewSet, basename="property")
router.register("units", views.UnitViewSet, basename="unit")
router.register("appliances", views.ApplianceViewSet, basename="appliance")
router.register("tenancies", views.TenancyViewSet, basename="tenancy")
router.register(
    "property-assignments",
    views.PropertyAssignmentViewSet,
    basename="property-assignment",
)

urlpatterns = [
    path(
        "resolve-property/",
        views.ResolvePropertyView.as_view(),
        name="resolve-property",
    ),
    *router.urls,
]
