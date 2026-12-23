from celery import Celery

from src.core.config import settings

app = Celery(
    "sfmshop",
    broker=settings.redis_url(settings.redis_db),
    backend=settings.redis_url(settings.redis_backend_db),
    )

app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    )