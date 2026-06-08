"""
Provider key validation ping (Step 13).

``validate_key`` performs a lightweight, no-cost round-trip against the provider
to confirm a key actually works before we route real AI traffic through it. For
Google Gemini this lists models with the supplied key.

The check is best-effort and dependency-tolerant: it prefers the
``google-generativeai`` SDK, falls back to the Gemini REST endpoint over
``urllib``, and surfaces a clear ``(ok, error)`` result the caller persists onto
the ``AIKey``. Network/credential failures return ``ok=False`` with a reason,
never an exception that would 500 the settings UI.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

_GEMINI_LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models?key={key}"


def validate_key(raw_key: str, provider: str = "gemini", *, timeout: int = 10):
    """Return ``(ok: bool, error: str)`` after pinging the provider."""
    raw_key = (raw_key or "").strip()
    if not raw_key:
        return False, "No API key provided."
    if provider != "gemini":
        return False, f"Unsupported provider '{provider}'."
    return _validate_gemini(raw_key, timeout=timeout)


def _validate_gemini(raw_key: str, *, timeout: int):
    # Prefer the official SDK when available.
    try:  # pragma: no cover - exercised only when SDK + network present
        import google.generativeai as genai

        genai.configure(api_key=raw_key)
        models = list(genai.list_models())
        if models:
            return True, ""
        return False, "Key accepted but no models are available to it."
    except ImportError:
        pass
    except Exception as exc:  # pragma: no cover - SDK/network errors
        return False, _clean_error(str(exc))

    # REST fallback (no SDK installed).
    url = _GEMINI_LIST_URL.format(key=raw_key)
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if payload.get("models"):
            return True, ""
        return False, "Key accepted but no models are available to it."
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            return False, "The provider rejected this API key."
        return False, f"Provider error (HTTP {exc.code})."
    except urllib.error.URLError as exc:
        return False, f"Could not reach the provider: {exc.reason}."
    except Exception as exc:  # pragma: no cover - defensive
        return False, _clean_error(str(exc))


def _clean_error(message: str) -> str:
    message = (message or "").strip().replace("\n", " ")
    return (message[:200] or "Validation failed.")
