"""Production settings."""
from .base import *  # noqa: F401,F403

DEBUG = False


# HTTPS / security hardening (terminate TLS at Nginx / upstream LB).
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Online integrations are explicit even in the HTTPS settings profile.
OFFLINE = env("GROUNDSKEEPER_OFFLINE", "true").lower() not in {"false", "0"}
if not OFFLINE:
    STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY = env("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", "")
    TWILIO_ACCOUNT_SID = env("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN", "")
    TWILIO_FROM_NUMBER = env("TWILIO_FROM_NUMBER", "")
    FRONTEND_BASE_URL = env("FRONTEND_BASE_URL", "")
