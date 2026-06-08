"""
AI request orchestration (Step 14).

:func:`run_ai` is the single choke-point every proxy endpoint goes through. It
enforces, in order:

1. **Access** (:mod:`ai.enforcement`), is AI enabled for this user, and which
   key serves it (Enterprise → org BYOK → user BYOK → platform)?
2. **Quota** (:mod:`ai.quota`), has the tenant hit its per-plan daily cap?
3. **Provider call** (:mod:`ai.gemini`), generic-branded Gemini proxy.

Every attempt is persisted as an :class:`~ai.models.AIResponse` (success *or*
error) so the AI History renders it and Step 15 monitoring can report usage.
**Zero fallback:** on provider failure we persist ``status=error`` and re-raise;
callers never receive synthesized content.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import enforcement, gemini, quota
from .models import AIResponse


class AIDisabled(Exception):
    """AI is not available for this user (no key / Enterprise key required)."""

    def __init__(self, reason: str, *, requires_org_key: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.requires_org_key = requires_org_key


class QuotaExceeded(Exception):
    """The tenant has reached its per-plan daily AI cap."""

    def __init__(self, status: "quota.QuotaStatus"):
        super().__init__("Daily AI quota reached.")
        self.status = status


@dataclass
class AIRun:
    response: AIResponse
    quota: "quota.QuotaStatus"


def run_ai(
    *,
    user,
    organization,
    feature: str,
    prompt: str,
    system: str = "",
    image_bytes: bytes = None,
    image_mime: str = "",
    want_json: bool = False,
    subject_type: str = "",
    subject_id: int = None,
) -> AIRun:
    """Run one AI request end-to-end. Raises AIDisabled / QuotaExceeded / GeminiError."""
    org = organization

    # 1) Access + key routing.
    access = enforcement.ai_access(user)
    if not access.enabled or not access.resolved_key:
        raise AIDisabled(
            access.reason or "AI is not available.",
            requires_org_key=access.requires_org_key,
        )

    # 2) Per-plan daily quota.
    q = quota.get_quota_status(org)
    if not q.allowed:
        raise QuotaExceeded(q)

    # 3) Provider call (zero fallback).
    try:
        result = gemini.generate(
            access.resolved_key,
            prompt,
            system=system,
            image_bytes=image_bytes,
            image_mime=image_mime,
            want_json=want_json,
        )
    except gemini.GeminiError as exc:
        # Persist the failed attempt (does NOT count toward quota: status=error).
        AIResponse.objects.create(
            organization=org,
            user=user,
            feature=feature,
            status=AIResponse.Status.ERROR,
            prompt=prompt,
            error=str(exc)[:512],
            key_source=access.key_source,
            model_name=gemini.default_model(),
            had_image=image_bytes is not None,
            subject_type=subject_type or "",
            subject_id=subject_id,
        )
        raise

    response_json = result.as_json() if want_json else {}
    record = AIResponse.objects.create(
        organization=org,
        user=user,
        feature=feature,
        status=AIResponse.Status.OK,
        prompt=prompt,
        response_text=result.text,
        response_json=response_json or {},
        key_source=access.key_source,
        model_name=result.model,
        prompt_tokens=result.prompt_tokens,
        response_tokens=result.response_tokens,
        total_tokens=result.total_tokens,
        latency_ms=result.latency_ms,
        had_image=image_bytes is not None,
        subject_type=subject_type or "",
        subject_id=subject_id,
    )

    # Re-read quota AFTER persisting so the caller sees the new remaining count.
    return AIRun(response=record, quota=quota.get_quota_status(org))
