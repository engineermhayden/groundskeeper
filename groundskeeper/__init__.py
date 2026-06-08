"""Groundskeeper project package.

Ensure the Celery app is imported when Django starts so shared_task uses it.
"""
from .celery import app as celery_app

__all__ = ("celery_app",)
