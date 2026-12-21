"""Celery application configuration (broker + worker settings)."""

from app.config.settings import settings
from celery import Celery
from celery.schedules import crontab

# Task modules live in app.tasks (Developer-owned) and are imported by the worker.
celery_app = Celery(
    "image_edit",
    broker=settings.celery_broker_url,
    # Small PoC: results share the broker Redis DB instead of a separate backend.
    backend=settings.celery_broker_url,
    # List task modules explicitly so the worker registers every task even when
    # app/tasks/__init__.py only re-exports the retention task.
    include=["app.tasks", "app.tasks.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    # Keep retrying the broker instead of crashing the worker.
    broker_connection_retry_on_startup=True,
)

# Temporary images live 2 days; sweep expired ones (GridFS + metadata) hourly.
celery_app.conf.beat_schedule = {
    "purge-expired-images": {
        "task": "images.purge_expired",
        "schedule": crontab(minute=0),
    },
}

# Alias so `celery -A app.config.celery worker` finds the application.
app = celery_app
