from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "txn_pipeline",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    # A single dirty CSV shouldn't be able to wedge the worker forever.
    task_time_limit=600,
    task_soft_time_limit=540,
)
