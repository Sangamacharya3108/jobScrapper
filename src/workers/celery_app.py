"""Celery worker configuration."""

from celery import Celery
from celery.schedules import crontab

from src.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "jobscout",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["src.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        # ── Crawling ──────────────────────────────────────────────────
        "crawl-all-sources": {
            "task": "src.workers.tasks.crawl_all_sources",
            "schedule": crontab(minute=0, hour="*/6"),
        },
        # ── Resume ────────────────────────────────────────────────────
        "sync-resumes": {
            "task": "src.workers.tasks.sync_resumes",
            "schedule": crontab(minute=0, hour=8),
        },
        # ── Expiry ────────────────────────────────────────────────────
        "expire-old-jobs": {
            "task": "src.workers.tasks.expire_old_jobs",
            "schedule": crontab(minute=0, hour=2),
        },
        # ── Verification (every 30 min) ───────────────────────────────
        "verify-pending-jobs": {
            "task": "src.workers.tasks.verify_pending_jobs",
            "schedule": crontab(minute="*/30"),
            "kwargs": {"batch_size": 100},
        },
        # ── Link health check (every 24 h at 3 AM) ───────────────────
        "link-health-check": {
            "task": "src.workers.tasks.link_health_check",
            "schedule": crontab(minute=0, hour=3),
            "kwargs": {"batch_size": 300},
        },
    },
)
