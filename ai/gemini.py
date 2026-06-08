"""
Server-side Google Gemini proxy client (Step 14), generic-branded, zero-fallback.

Every AI feature (assistant chat, receipt/invoice OCR auto-extract, move-out
summarizer) calls into :func:`generate` here. The client:

* prefers the official ``google-generativeai`` SDK, then falls back to the
  Gemini REST endpoint over ``urllib`` (no SDK required);
* supports an optional inline image part for vision/OCR;
* can request a JSON response (``response_mime_type=application/json``) for the
  auto-extract features;
* returns a structured :class:`GeminiResult` with text + token usage + latency.

**Zero-fallback policy:** if the provider errors or returns no content, this
raises :class:`GeminiError`. Callers must surface the failure, never synthesize
or return canned/placeholder content. The model name is read from
``settings.GEMINI_MODEL`` and the UI never mentions "Gemini" (generic branding).
"""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Optional

from django.conf import settings

_REST_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent?key={key}"
)


class GeminiError(RuntimeError):
    """Raised on any provider failure. Triggers the zero-fallback error path."""


@dataclass
class GeminiResult:
    text: str
    model: str
    prompt_tokens: int = 0
    response_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    raw: dict = field(default_factory=dict)

    def as_json(self) -> Optional[dict]:
        """Parse ``text`` as JSON (for OCR auto-extract). ``None`` if not JSON."""
        text = (self.text or "").strip()
        if not text:
            return None
        # Strip a ```json … ``` fence if the model added one.
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
        try:
            return json.loads(text)
        except (ValueError, TypeError):
            return None


def default_model() -> str:
    return getattr(settings, "GEMINI_MODEL", "") or "gemini-3-flash-preview"


def generate(
    api_key: str,
    prompt: str,
    *,
    system: str = "",
    image_bytes: Optional[bytes] = None,
    image_mime: str = "",
    want_json: bool = False,
    model: str = "",
    timeout: int = 45,
) -> GeminiResult:
    """
    Call Gemini once and return a :class:`GeminiResult`.

    Raises :class:`GeminiError` on any failure (no fallback content).
    """
    api_key = (api_key or "").strip()
    if not api_key:
        raise GeminiError("No AI key available to serve this request.")
    prompt = (prompt or "").strip()
    if not prompt and image_bytes is None:
        raise GeminiError("Nothing to send to the AI.")

    model = model or default_model()
    started = time.monotonic()

    # Prefer the official SDK when importable.
    try:
        result = _generate_sdk(
            api_key, prompt, system, image_bytes, image_mime, want_json, model
        )
    except ImportError:
        result = _generate_rest(
            api_key, prompt, system, image_bytes, image_mime, want_json, model, timeout
        )

    result.latency_ms = int((time.monotonic() - started) * 1000)
    if not (result.text or "").strip():
        raise GeminiError("The AI returned an empty response.")
    return result


# ---------------------------------------------------------------------------
# SDK path
# ---------------------------------------------------------------------------
def _generate_sdk(
    api_key, prompt, system, image_bytes, image_mime, want_json, model
) -> GeminiResult:
    import google.generativeai as genai  # may raise ImportError

    try:
        genai.configure(api_key=api_key)
        generation_config = {}
        if want_json:
            generation_config["response_mime_type"] = "application/json"
        gm = genai.GenerativeModel(
            model_name=model,
            system_instruction=system or None,
            generation_config=generation_config or None,
        )
        parts = []
        if image_bytes is not None:
            parts.append(
                {"mime_type": image_mime or "image/jpeg", "data": image_bytes}
            )
        parts.append(prompt)
        resp = gm.generate_content(parts)
        text = getattr(resp, "text", "") or ""
        usage = getattr(resp, "usage_metadata", None)
        pt = int(getattr(usage, "prompt_token_count", 0) or 0)
        rt = int(getattr(usage, "candidates_token_count", 0) or 0)
        tt = int(getattr(usage, "total_token_count", 0) or 0) or (pt + rt)
        return GeminiResult(
            text=text,
            model=model,
            prompt_tokens=pt,
            response_tokens=rt,
            total_tokens=tt,
        )
    except ImportError:  # re-raise so generate() can fall back to REST
        raise
    except Exception as exc:  # pragma: no cover - provider/network errors
        raise GeminiError(_clean(str(exc))) from exc


# ---------------------------------------------------------------------------
# REST fallback
# ---------------------------------------------------------------------------
def _generate_rest(
    api_key, prompt, system, image_bytes, image_mime, want_json, model, timeout
) -> GeminiResult:
    parts = []
    if image_bytes is not None:
        parts.append(
            {
                "inline_data": {
                    "mime_type": image_mime or "image/jpeg",
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            }
        )
    parts.append({"text": prompt})

    body = {"contents": [{"role": "user", "parts": parts}]}
    if system:
        body["system_instruction"] = {"parts": [{"text": system}]}
    if want_json:
        body["generationConfig"] = {"response_mime_type": "application/json"}

    url = _REST_URL.format(model=model, key=api_key)
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("error", {}).get(
                "message", ""
            )
        except Exception:  # pragma: no cover
            detail = ""
        if exc.code in (400, 401, 403):
            raise GeminiError(
                _clean(detail) or "The provider rejected the AI request (auth/key)."
            ) from exc
        if exc.code == 429:
            raise GeminiError("The AI provider rate-limited this request.") from exc
        raise GeminiError(
            _clean(detail) or f"AI provider error (HTTP {exc.code})."
        ) from exc
    except urllib.error.URLError as exc:
        raise GeminiError(f"Could not reach the AI provider: {exc.reason}.") from exc
    except Exception as exc:  # pragma: no cover - defensive
        raise GeminiError(_clean(str(exc))) from exc

    candidates = payload.get("candidates") or []
    if not candidates:
        # Could be a safety block, surface, do not fabricate.
        fb = payload.get("promptFeedback", {})
        reason = fb.get("blockReason") or "no content returned"
        raise GeminiError(f"The AI returned no answer ({reason}).")

    text_parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in text_parts)
    usage = payload.get("usageMetadata", {})
    pt = int(usage.get("promptTokenCount", 0) or 0)
    rt = int(usage.get("candidatesTokenCount", 0) or 0)
    tt = int(usage.get("totalTokenCount", 0) or 0) or (pt + rt)
    return GeminiResult(
        text=text,
        model=model,
        prompt_tokens=pt,
        response_tokens=rt,
        total_tokens=tt,
        raw=payload,
    )


def _clean(message: str) -> str:
    message = (message or "").strip().replace("\n", " ")
    return message[:480] or "AI request failed."
