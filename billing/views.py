"""DRF viewset for billing plans (admin write, all-roles read)."""
from __future__ import annotations

from core.viewsets import ReferenceDataViewSet

from .models import Plan
from .serializers import PlanSerializer


class PlanViewSet(ReferenceDataViewSet):
    queryset = Plan.objects.all()
    serializer_class = PlanSerializer
    filterset_fields = ("is_active", "is_system", "is_public")
    search_fields = ("slug", "name", "description")
    ordering_fields = ("sort_order", "name", "monthly_price_cents", "created_at")
