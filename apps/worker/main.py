"""Celery worker entry point: celery -A apps.worker.main:celery_app worker."""

from apps.worker.celery_app import celery_app

__all__ = ["celery_app"]
