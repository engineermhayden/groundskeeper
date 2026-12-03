"""Test settings, faster password hashing, in-memory channel layer."""
from .base import *  # noqa: F401,F403

DEBUG = False

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

CHANNEL_LAYERS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"},
}

SECRET_KEY = "test-suite-disposable-key"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
