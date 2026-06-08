"""Development settings."""
from .base import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = ["*"]

# Console email backend in dev.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
