"""
Symmetric encryption helpers for at-rest secrets (Step 13 AI keys).

Provider API keys are stored encrypted with Fernet (AES-128-CBC + HMAC). The
Fernet key comes from ``settings.FERNET_KEY`` when present; otherwise it is
deterministically derived from ``settings.SECRET_KEY`` so the dev stack works
out of the box. In production a dedicated ``FERNET_KEY`` MUST be configured so
secrets survive a ``SECRET_KEY`` rotation.
"""
from __future__ import annotations

import base64
import hashlib

from django.conf import settings

try:  # pragma: no cover - import guard
    from cryptography.fernet import Fernet, InvalidToken
except Exception:  # pragma: no cover
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment]


class EncryptionUnavailable(RuntimeError):
    """Raised when the cryptography backend is not importable."""


class DecryptionError(RuntimeError):
    """
    Raised when ciphertext cannot be decrypted.

    This typically means the active Fernet key no longer matches the one used to
    encrypt the value (for example ``FERNET_KEY``/``SECRET_KEY`` changed after the
    secret was stored), or the stored token was tampered with. The secret must be
    re-entered so it is re-encrypted with the current key.
    """


def _fernet_key() -> bytes:
    """Return a valid 32-byte url-safe base64 Fernet key."""
    configured = (getattr(settings, "FERNET_KEY", "") or "").strip()
    if configured:
        # Accept either a ready Fernet key or arbitrary text we normalize.
        try:
            raw = configured.encode("utf-8")
            base64.urlsafe_b64decode(raw)
            if len(raw) == 44:  # canonical Fernet key length
                return raw
        except Exception:
            pass
        digest = hashlib.sha256(configured.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)
    # Derive deterministically from SECRET_KEY for dev convenience.
    digest = hashlib.sha256(
        ("groundskeeper-fernet::" + settings.SECRET_KEY).encode("utf-8")
    ).digest()
    return base64.urlsafe_b64encode(digest)


def _cipher():
    if Fernet is None:
        raise EncryptionUnavailable("cryptography is not installed.")
    return Fernet(_fernet_key())


def encrypt(plaintext: str) -> str:
    """Encrypt a unicode string, returning url-safe base64 ciphertext text."""
    if plaintext is None:
        plaintext = ""
    token = _cipher().encrypt(plaintext.encode("utf-8"))
    return token.decode("utf-8")


def decrypt(token: str) -> str:
    """Decrypt ciphertext produced by :func:`encrypt`.

    Raises :class:`DecryptionError` when the token cannot be decrypted with the
    current key (wrong/rotated key or tampered ciphertext).
    """
    if not token:
        return ""
    try:
        return _cipher().decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise DecryptionError(
            "Stored secret could not be decrypted with the current FERNET_KEY. "
            "The key must be re-entered."
        ) from exc
