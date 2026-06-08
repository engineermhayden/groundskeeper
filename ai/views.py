"""
DRF API for AI keys, validation, and AI-access status (Step 13).

Exposes tenant-scoped CRUD for :class:`~ai.models.AIKey` plus:

* ``POST /api/ai-keys/{id}/validate/``, ping the provider, persist the result,
  and recompute the BYOK Stripe discount.
* ``GET  /api/ai-keys/mine/``, the caller's personal keys.
* ``GET  /api/ai-keys/status/``, the resolved AI-access decision for the caller
  (Enterprise key-required state, key routing source, discount state).

Personal keys are managed by any AI-enabled member; organization-level keys may
only be added/edited by organization admins. The raw secret is never returned.
"""
from __future__ import annotations

from django.db.models import Q
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasRolePermission, IsActiveOrgMember
from core.viewsets import TenantModelViewSet

from . import enforcement, gemini, prompts, quota, service, validation
from .models import AIKey, AIResponse
from .serializers import (
    AIKeySerializer,
    AIResponseSerializer,
    AssistRequestSerializer,
    MoveOutSummaryRequestSerializer,
    OCRRequestSerializer,
)

def _org_of(request):
    return getattr(request, "organization", None) or getattr(
        request.user, "organization", None
    )


def _is_admin(user) -> bool:
    return bool(getattr(user, "is_superuser", False) or getattr(user, "is_org_admin", False))


class AIKeyViewSet(TenantModelViewSet):
    """Tenant-scoped CRUD + validation for BYO AI keys."""

    serializer_class = AIKeySerializer
    queryset = AIKey.objects.all()
    required_read_permission = "use-ai"
    required_permission = "use-ai"
    search_fields = ["label", "key_hint"]
    filterset_fields = ["provider", "scope", "is_active", "validation_state"]
    ordering_fields = ["created_at", "validation_state", "scope"]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if _is_admin(user):
            return qs
        # Non-admins see org-level keys (masked) and their own personal keys.
        return qs.filter(Q(scope=AIKey.Scope.ORGANIZATION) | Q(user=user))

    # -- Writes -------------------------------------------------------------
    def perform_create(self, serializer):
        user = self.request.user
        org = _org_of(self.request)
        scope = serializer.validated_data.get("scope", AIKey.Scope.USER)
        if scope == AIKey.Scope.ORGANIZATION:
            if not _is_admin(user):
                raise PermissionDenied(
                    "Only organization admins can add an organization-level key."
                )
            serializer.save(organization=org, user=None)
        else:
            serializer.save(organization=org, user=user)

    def perform_update(self, serializer):
        instance = serializer.instance
        user = self.request.user
        if instance.scope == AIKey.Scope.ORGANIZATION and not _is_admin(user):
            raise PermissionDenied(
                "Only organization admins can manage an organization-level key."
            )
        if instance.user_id and instance.user_id != user.id and not _is_admin(user):
            raise PermissionDenied("You can only manage your own AI keys.")
        serializer.save()
        enforcement.recompute_byok_discount(_org_of(self.request))

    def perform_destroy(self, instance):
        user = self.request.user
        if instance.scope == AIKey.Scope.ORGANIZATION and not _is_admin(user):
            raise PermissionDenied(
                "Only organization admins can remove an organization-level key."
            )
        if instance.user_id and instance.user_id != user.id and not _is_admin(user):
            raise PermissionDenied("You can only remove your own AI keys.")
        instance.delete()  # soft delete
        enforcement.recompute_byok_discount(_org_of(self.request))

    # -- Validation ---------------------------------------------------------
    @action(detail=True, methods=["post"], url_path="validate")
    def validate_key(self, request, *args, **kwargs):
        instance = self.get_object()
        ok, error = validation.validate_key(instance.get_key(), instance.provider)
        if ok:
            instance.mark_valid()
        else:
            instance.mark_invalid(error)
        instance.save(
            update_fields=[
                "validation_state",
                "last_validated_at",
                "validation_error",
                "updated_at",
            ]
        )
        # A change in validity may switch the BYOK discount on/off.
        enforcement.recompute_byok_discount(_org_of(request))
        serializer = self.get_serializer(instance)
        return Response(
            {"valid": ok, "error": error, "key": serializer.data},
            status=status.HTTP_200_OK,
        )

    # -- Read helpers -------------------------------------------------------
    @action(detail=False, methods=["get"], url_path="mine")
    def mine(self, request, *args, **kwargs):
        qs = self.get_queryset().filter(user=request.user, scope=AIKey.Scope.USER)
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="status")
    def ai_status(self, request, *args, **kwargs):
        org = _org_of(request)
        access = enforcement.ai_access(request.user)
        sub = getattr(org, "subscription", None) if org is not None else None
        from accounts.models import Organization

        is_enterprise = bool(
            org is not None and org.plan_tier == Organization.PlanTier.ENTERPRISE
        )
        return Response(
            {
                "enabled": access.enabled,
                "key_source": access.key_source,
                "uses_byok": access.uses_byok,
                "reason": access.reason,
                "requires_org_key": access.requires_org_key,
                "is_enterprise": is_enterprise,
                "plan_tier": getattr(org, "plan_tier", "free"),
                "org_has_valid_key": enforcement.valid_org_key(org) is not None,
                "org_has_valid_byok": enforcement.organization_has_valid_byok(org),
                "byok_discount_active": bool(
                    getattr(sub, "byok_discount_active", False)
                ),
                "can_manage_org_key": _is_admin(request.user),
            }
        )


# ===========================================================================
# Step 14, AI feature proxy endpoints + AI History + quota/prompts
# ===========================================================================
MAX_IMAGE_BYTES = 12 * 1024 * 1024  # 12 MiB guardrail for OCR uploads


class _AIProxyBase(APIView):
    """Shared base: AI-enabled members only; maps service errors to HTTP."""

    permission_classes = [IsActiveOrgMember, HasRolePermission]
    required_permission = "use-ai"

    def _run(self, request, *, feature, prompt, **kwargs):
        org = _org_of(request)
        try:
            run = service.run_ai(
                user=request.user,
                organization=org,
                feature=feature,
                prompt=prompt,
                **kwargs,
            )
        except service.AIDisabled as exc:
            return Response(
                {
                    "detail": exc.reason,
                    "code": "ai_disabled",
                    "requires_org_key": exc.requires_org_key,
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        except service.QuotaExceeded as exc:
            return Response(
                {
                    "detail": (
                        "You've reached your plan's daily AI limit. Try again "
                        "tomorrow or upgrade your plan."
                    ),
                    "code": "quota_exceeded",
                    "quota": exc.status.to_dict(),
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        except gemini.GeminiError as exc:
            # Zero fallback: surface the failure, no canned content.
            return Response(
                {"detail": str(exc), "code": "ai_error"},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return run

    @staticmethod
    def _ok_payload(run):
        data = AIResponseSerializer(run.response).data
        data["quota"] = run.quota.to_dict()
        return Response(data, status=status.HTTP_200_OK)


class AIAssistView(_AIProxyBase):
    """Generic AI assistant + work-order assistant (text in, text out)."""

    def post(self, request, *args, **kwargs):
        ser = AssistRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        feature = data.get("feature") or AIResponse.Feature.ASSISTANT
        prompt = data["prompt"]
        context = (data.get("context") or "").strip()
        full_prompt = f"{prompt}\n\nContext:\n{context}" if context else prompt
        system = (
            "You are a helpful assistant inside a property-management platform. "
            "Be concise, practical, and professional. Do not give legal advice."
        )
        run = self._run(
            request,
            feature=feature,
            prompt=full_prompt,
            system=system,
            subject_type=(data.get("subject_type") or ""),
            subject_id=data.get("subject_id"),
        )
        if isinstance(run, Response):
            return run
        return self._ok_payload(run)


class AIExtractDocumentView(_AIProxyBase):
    """Receipt / invoice OCR auto-extract (image in, structured JSON out)."""

    def post(self, request, *args, **kwargs):
        ser = OCRRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        doc_type = data.get("document_type") or "receipt"

        image_bytes, image_mime, err = self._load_image(request, data)
        if err:
            return Response({"detail": err, "code": "bad_image"}, status=400)

        feature = (
            AIResponse.Feature.INVOICE_OCR
            if doc_type == "invoice"
            else AIResponse.Feature.RECEIPT_OCR
        )
        fields = (
            "vendor_name, invoice_number, issue_date (YYYY-MM-DD), due_date "
            "(YYYY-MM-DD), currency, subtotal, tax, total, and a line_items array "
            "of {description, quantity, unit_price, amount}"
            if doc_type == "invoice"
            else "vendor_name, purchase_date (YYYY-MM-DD), currency, subtotal, "
            "tax, total, payment_method, category, and a line_items array of "
            "{description, quantity, unit_price, amount}"
        )
        prompt = (
            f"Extract the data from this {doc_type} image. Respond with ONLY a "
            f"JSON object with these keys: {fields}. Use numbers (not strings) for "
            "money amounts in major units (e.g. dollars). Use null for anything "
            "not present. Do not invent values."
        )
        run = self._run(
            request,
            feature=feature,
            prompt=prompt,
            image_bytes=image_bytes,
            image_mime=image_mime,
            want_json=True,
        )
        if isinstance(run, Response):
            return run
        return self._ok_payload(run)

    def _load_image(self, request, data):
        """Return (bytes, mime, error)."""
        import base64 as _b64

        upload = data.get("file")
        if upload is not None:
            if upload.size and upload.size > MAX_IMAGE_BYTES:
                return None, "", "Image is too large (max 12 MB)."
            return upload.read(), (
                getattr(upload, "content_type", "") or data.get("mime_type") or "image/jpeg"
            ), ""

        b64 = (data.get("image_base64") or "").strip()
        if b64:
            if "," in b64 and b64.lower().startswith("data:"):
                header, b64 = b64.split(",", 1)
            try:
                raw = _b64.b64decode(b64)
            except Exception:
                return None, "", "Could not decode the base64 image."
            if len(raw) > MAX_IMAGE_BYTES:
                return None, "", "Image is too large (max 12 MB)."
            return raw, (data.get("mime_type") or "image/jpeg"), ""

        media_id = data.get("media_id")
        if media_id:
            raw, mime = self._load_media(request, media_id)
            if raw is None:
                return None, "", "Could not load that media asset."
            return raw, mime, ""
        return None, "", "No image supplied."

    def _load_media(self, request, media_id):
        try:
            from medialib.models import MediaAsset
            from medialib import s3

            org = _org_of(request)
            asset = MediaAsset.global_objects.filter(
                organization=org, pk=media_id
            ).first()
            if asset is None:
                return None, ""
            mime = asset.mime_type or "image/jpeg"
            if asset.storage_key:
                raw = s3.download_bytes(asset.storage_key)
                if raw:
                    return raw, mime
            if getattr(asset, "file", None):
                with asset.file.open("rb") as fh:
                    return fh.read(), mime
        except Exception:
            return None, ""
        return None, ""


class AIMoveOutSummaryView(_AIProxyBase):
    """Move-out summarizer (text/record in, narrative summary out)."""

    def post(self, request, *args, **kwargs):
        ser = MoveOutSummaryRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        text = (data.get("text") or "").strip()
        subject_type, subject_id = "", None

        move_out_id = data.get("move_out_id")
        if move_out_id:
            built, subject_type, subject_id = self._build_moveout_text(request, move_out_id)
            if built is None:
                return Response(
                    {"detail": "Move-out record not found.", "code": "not_found"},
                    status=404,
                )
            text = f"{built}\n\n{text}".strip()

        prompt = (
            "Summarize this tenant move-out file for the permanent archive. "
            "Produce a short, professional narrative covering: the tenant and "
            "unit, key dates (move-in, move-out, inspection), the deposit held, "
            "itemized deductions and any additional charges, and the final refund "
            "or balance owed. Do not invent figures.\n\n" + text
        )
        run = self._run(
            request,
            feature=AIResponse.Feature.MOVEOUT_SUMMARY,
            prompt=prompt,
            subject_type=subject_type,
            subject_id=subject_id,
        )
        if isinstance(run, Response):
            return run
        return self._ok_payload(run)

    def _build_moveout_text(self, request, move_out_id):
        try:
            from accounting.models import MoveOutAccounting

            org = _org_of(request)
            mo = MoveOutAccounting.global_objects.filter(
                organization=org, pk=move_out_id
            ).first()
            if mo is None:
                return None, "", None
            lines = [
                f"Reference: {getattr(mo, 'number', '')}",
                f"Tenant: {getattr(mo, 'tenant_name', '')}",
                f"Move-in: {getattr(mo, 'move_in_date', '')}",
                f"Move-out: {getattr(mo, 'move_out_date', '')}",
                f"Inspection: {getattr(mo, 'inspection_date', '')}",
                f"Deposit held (cents): {getattr(mo, 'deposit_held_cents', 0)}",
                f"Summary: {getattr(mo, 'summary', '')}",
            ]
            for dl in mo.disposition_lines.all():
                lines.append(
                    f"- {getattr(dl, 'kind', '')}: {getattr(dl, 'description', '')} "
                    f"= {getattr(dl, 'amount_cents', 0)} cents"
                )
            return "\n".join(str(x) for x in lines), "accounting.moveoutaccounting", mo.pk
        except Exception:
            return None, "", None


class AIQuotaView(APIView):
    """Read the caller's tenant AI quota status + access decision."""

    permission_classes = [IsActiveOrgMember]

    def get(self, request, *args, **kwargs):
        org = _org_of(request)
        access = enforcement.ai_access(request.user)
        q = quota.get_quota_status(org)
        return Response(
            {
                "quota": q.to_dict(),
                "enabled": access.enabled,
                "key_source": access.key_source,
                "reason": access.reason,
                "requires_org_key": access.requires_org_key,
                "can_use_ai": bool(access.enabled and q.allowed),
            }
        )


class AIPromptsView(APIView):
    """Pre-canned starter prompts for the assistant UI."""

    permission_classes = [IsActiveOrgMember]

    def get(self, request, *args, **kwargs):
        feature = request.query_params.get("feature", "")
        return Response({"prompts": prompts.for_feature(feature)})


class AIResponseViewSet(TenantModelViewSet):
    """Read-only AI History feed (chat bubbles)."""

    serializer_class = AIResponseSerializer
    queryset = AIResponse.objects.all().select_related("user")
    required_read_permission = "use-ai"
    required_permission = "use-ai"
    http_method_names = ["get", "delete", "head", "options"]
    search_fields = ["prompt", "response_text"]
    filterset_fields = ["feature", "status"]
    ordering_fields = ["created_at", "feature"]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        # Non-admins see only their own AI history.
        if not _is_admin(user):
            qs = qs.filter(user=user)
        mine = self.request.query_params.get("mine")
        if mine in ("1", "true", "True"):
            qs = qs.filter(user=user)
        return qs
