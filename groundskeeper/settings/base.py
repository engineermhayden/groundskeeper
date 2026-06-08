"""
Base Django settings for the Groundskeeper™ property management platform.

Environment-specific settings (dev, prod, test) extend this module.
This is a greenfield v2 build; it does not touch the v1 prototype.
"""
from __future__ import annotations

import os
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    USE_S3=(bool, False),
)

# Load .env if present (no-op in containers that inject env vars directly).
environ.Env.read_env(os.path.join(BASE_DIR, ".env"))

SECRET_KEY = env("DJANGO_SECRET_KEY", default="insecure-dev-key-change-me")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["*"])
CSRF_TRUSTED_ORIGINS = env.list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    default=["http://localhost:8080", "http://127.0.0.1:8080"],
)

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "corsheaders",
    "channels",
    "storages",
    "django_filters",
    "django_celery_beat",
]

LOCAL_APPS: list[str] = [
    "core",
    "accounts",
    "reference",
    "billing",
    "properties",
    "workorders",
    "medialib",
    "accounting",
    "timetracking",
    "messaging",
    "ai",
    "monitoring",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.CurrentTenantMiddleware",
    "core.middleware.NoCacheHTMLMiddleware",
]

ROOT_URLCONF = "groundskeeper.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.ui_settings",
                "core.context_processors.nav_permissions",
            ],
        },
    },
]

WSGI_APPLICATION = "groundskeeper.wsgi.application"
ASGI_APPLICATION = "groundskeeper.asgi.application"

# ---------------------------------------------------------------------------
# Database, PostGIS-enabled PostgreSQL
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env("POSTGRES_DB", default="groundskeeper"),
        "USER": env("POSTGRES_USER", default="groundskeeper"),
        "PASSWORD": env("POSTGRES_PASSWORD", default="groundskeeper"),
        "HOST": env("POSTGRES_HOST", default="db"),
        "PORT": env("POSTGRES_PORT", default="5432"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

AUTH_USER_MODEL = "accounts.User"

# Where `login_required` / `redirect_to_login` send unauthenticated browser
# users, and where they land after a successful sign-in. These MUST point at
# real routes, the Django defaults (``/accounts/login/``) 404 in this project.
LOGIN_URL = "/auth/login/"
LOGIN_REDIRECT_URL = "/app/today/"
LOGOUT_REDIRECT_URL = "/"

# ---------------------------------------------------------------------------
# Email + auth flows (signup activation / password reset)
# ---------------------------------------------------------------------------
DEFAULT_FROM_EMAIL = env(
    "DJANGO_DEFAULT_FROM_EMAIL", default="Groundskeeper <no-reply@groundskeeper.test>"
)
# Absolute base URL used to build activation / password-reset links in emails.
# Falls back to the request origin when empty.
FRONTEND_BASE_URL = env("FRONTEND_BASE_URL", default="")
# Validity window (seconds) for activation + password-reset tokens.
PASSWORD_RESET_TIMEOUT = env.int("PASSWORD_RESET_TIMEOUT", default=259200)  # 3 days

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static / Media
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------------------
# DRF
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework.authentication.SessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
}

# ---------------------------------------------------------------------------
# Channels (Redis channel layer)
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://redis:6379/0")

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {"hosts": [REDIS_URL]},
    },
}

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://redis:6379/1")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default="redis://redis:6379/2")
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Periodic tasks. Recurring maintenance schedules are scanned hourly and any
# due ones spawn fresh work orders (Step 8).
CELERY_BEAT_SCHEDULE = {
    "generate-due-work-orders": {
        "task": "workorders.generate_due_work_orders",
        "schedule": 3600.0,  # every hour
    },
    # Step 15 monitoring microservices.
    "monitoring-sync-subscriptions": {
        "task": "monitoring.sync_subscriptions",
        "schedule": 300.0,  # every 5 minutes, reconcile with Stripe
    },
    "monitoring-ai-usage": {
        "task": "monitoring.monitor_ai_usage",
        "schedule": 300.0,  # every 5 minutes, raise 80/95/100% quota alerts
    },
    "monitoring-system-health": {
        "task": "monitoring.run_system_health_check",
        "schedule": 120.0,  # every 2 minutes, DB/Redis/Celery/storage probe
    },
}

# Estimated AI cost per 1,000 tokens (USD), used by the admin dashboard to turn
# persisted Gemini token counts into per-tenant cost figures (Step 15).
AI_COST_PER_1K_TOKENS = env("AI_COST_PER_1K_TOKENS", default="0.0004")

# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env.list(
    "CORS_ALLOWED_ORIGINS",
    default=["http://localhost:8080", "http://127.0.0.1:8080"],
)

# ---------------------------------------------------------------------------
# Object storage, S3 / MinIO via django-storages when USE_S3 is enabled
# ---------------------------------------------------------------------------
USE_S3 = env.bool("USE_S3", default=False)

AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID", default="")
AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY", default="")
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME", default="groundskeeper-media")
AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL", default="") or None
# Browser-reachable endpoint used to sign upload/download URLs handed to the
# client (the internal ``AWS_S3_ENDPOINT_URL`` is not resolvable outside the
# Docker network). In prod with real AWS S3 this can stay blank.
AWS_S3_PUBLIC_ENDPOINT_URL = env("AWS_S3_PUBLIC_ENDPOINT_URL", default="") or None
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME", default="us-east-1")
AWS_S3_SIGNATURE_VERSION = "s3v4"
AWS_DEFAULT_ACL = None
AWS_S3_FILE_OVERWRITE = False
AWS_QUERYSTRING_EXPIRE = env.int("AWS_QUERYSTRING_EXPIRE", default=3600)

if USE_S3:
    STORAGES["default"] = {"BACKEND": "storages.backends.s3boto3.S3Boto3Storage"}

# ---------------------------------------------------------------------------
# Integrations (configured in later steps)
# ---------------------------------------------------------------------------
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_PUBLISHABLE_KEY = env("STRIPE_PUBLISHABLE_KEY", default="")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")
# Stripe coupon applied for the BYO-AI-key monthly discount (Step 5 + 13).
STRIPE_BYOK_COUPON_ID = env("STRIPE_BYOK_COUPON_ID", default="")

GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
GEMINI_MODEL = env("GEMINI_MODEL", default="gemini-3-flash-preview")

FERNET_KEY = env("FERNET_KEY", default="")

TWILIO_ACCOUNT_SID = env("TWILIO_ACCOUNT_SID", default="")
TWILIO_AUTH_TOKEN = env("TWILIO_AUTH_TOKEN", default="")
TWILIO_FROM_NUMBER = env("TWILIO_FROM_NUMBER", default="")

# ---------------------------------------------------------------------------
# Rocket.Chat support / live-chat widget (Step 16)
# ---------------------------------------------------------------------------
# Base URL of the Rocket.Chat server hosting the Livechat widget (e.g.
# "https://support.groundskeeper.app"). When blank the in-app support launcher
# falls back to a mailto link so the UI degrades gracefully.
ROCKETCHAT_LIVECHAT_URL = env("ROCKETCHAT_LIVECHAT_URL", default="")
SUPPORT_EMAIL = env("SUPPORT_EMAIL", default="support@groundskeeper.app")

# ---------------------------------------------------------------------------
# Realtime connectivity UI. Seconds the live (websocket) connection may stay
# down before the footer "reconnecting" banner is shown. The header status
# dot flips to red immediately; only the banner waits out this grace period so
# brief reconnect blips don't flash a banner on every page.
REALTIME_OFFLINE_GRACE_SECONDS = env.int("REALTIME_OFFLINE_GRACE_SECONDS", default=10)

# Seed admin credentials consumed by the seed_accounts command.
DJANGO_SUPERUSER_EMAIL = env("DJANGO_SUPERUSER_EMAIL", default="admin@groundskeeper.test")
DJANGO_SUPERUSER_PASSWORD = env("DJANGO_SUPERUSER_PASSWORD", default="changeme-admin")

# ---------------------------------------------------------------------------
# Security defaults (tightened in prod settings)
# ---------------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
