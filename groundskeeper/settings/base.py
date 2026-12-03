"""
Base Django settings for the Groundskeeper™ property management platform.

Environment-specific settings (dev, prod, test) extend this module.
This is a greenfield v2 build; it does not touch the v1 prototype.
"""
from __future__ import annotations

import os

from ipaddress import ip_address
from django.core.exceptions import ImproperlyConfigured
from groundskeeper.config import ROOT as BASE_DIR, configure

configure()
env = os.environ.get

SECRET_KEY = env("DJANGO_SECRET_KEY", "")
DEBUG = False
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(",")
OFFLINE = True
# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "corsheaders",
    "channels",
    "django_filters",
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
    "ai",  # Migration history only.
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
# Database, PostgreSQL
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "groundskeeper"),
        "USER": env("POSTGRES_USER", "groundskeeper"),
        "PASSWORD": env("POSTGRES_PASSWORD", ""),
        "HOST": env("POSTGRES_HOST", "127.0.0.1"),
        "PORT": env("POSTGRES_PORT", "5432"),
    }
}

db_host = DATABASES["default"]["HOST"]
if db_host and db_host != "localhost" and not db_host.startswith("/"):
    try:
        local_database = ip_address(db_host).is_loopback
    except ValueError:
        local_database = False
    if not local_database:
        raise ImproperlyConfigured("Set POSTGRES_HOST to a loopback address or PostgreSQL socket directory.")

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
    "DJANGO_DEFAULT_FROM_EMAIL", "Groundskeeper <no-reply@groundskeeper.test>"
)
# Absolute origin for workstation email links.
FRONTEND_BASE_URL = "http://127.0.0.1:8080"
# Validity window (seconds) for activation + password-reset tokens.
PASSWORD_RESET_TIMEOUT = int(env("PASSWORD_RESET_TIMEOUT", "259200"))  # 3 days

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
    "default": {"BACKEND": "core.private_files.PrivateStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}

MEDIA_URL = "/media/"
MEDIA_ROOT = (BASE_DIR / env("MEDIA_ROOT", "data/media")).resolve()
if any(MEDIA_ROOT.is_relative_to(path.resolve()) or path.resolve().is_relative_to(MEDIA_ROOT)
       for path in [STATIC_ROOT, *STATICFILES_DIRS]):
    raise ImproperlyConfigured("Set MEDIA_ROOT to a private directory outside collected and source static assets.")
EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
EMAIL_FILE_PATH = BASE_DIR / "data" / "email"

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
# All HTTP handlers, websocket consumers and scheduled jobs share one ASGI process.
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
CORS_ALLOWED_ORIGINS = ["http://localhost:8080", "http://127.0.0.1:8080"]
STRIPE_SECRET_KEY = STRIPE_PUBLISHABLE_KEY = STRIPE_WEBHOOK_SECRET = ""
SUPPORT_EMAIL = env("SUPPORT_EMAIL", "support@groundskeeper.app")

# ---------------------------------------------------------------------------
# Realtime connectivity UI. Seconds the live (websocket) connection may stay
# down before the footer "reconnecting" banner is shown. The header status
# dot flips to red immediately; only the banner waits out this grace period so
# brief reconnect blips don't flash a banner on every page.
REALTIME_OFFLINE_GRACE_SECONDS = int(env("REALTIME_OFFLINE_GRACE_SECONDS", "10"))

# Seed admin credentials consumed by the seed_accounts command.
DJANGO_SUPERUSER_EMAIL = env("DJANGO_SUPERUSER_EMAIL", "admin@groundskeeper.test")
DJANGO_SUPERUSER_PASSWORD = env("DJANGO_SUPERUSER_PASSWORD", "")

# ---------------------------------------------------------------------------
DEMO_MANAGER_PASSWORD = env("DEMO_MANAGER_PASSWORD", "")
DEMO_TECH_PASSWORD = env("DEMO_TECH_PASSWORD", "")
