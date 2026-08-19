"""Configured Celery application imported by workers and task producers."""

from packages.config import load_ingestion_settings
from packages.ingestion import create_celery_app

celery_app = create_celery_app(load_ingestion_settings())

__all__ = ["celery_app"]
