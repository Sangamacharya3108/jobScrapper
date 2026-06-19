"""Celery background tasks."""

import asyncio

from src.core.logging import get_logger
from src.services.crawl_runner import (
    crawl_all_sources as async_crawl_all,
    crawl_source as async_crawl_source,
    expire_old_jobs as async_expire_old_jobs,
    run_link_health_check as async_link_health_check,
    sync_resumes as async_sync_resumes,
    verify_pending_jobs as async_verify_pending,
)
from src.workers.celery_app import celery_app

logger = get_logger(__name__)


def run_async(coro):
    """Run an async coroutine in a fresh event loop (Celery worker context).

    Always closes the loop — even on exception — to avoid resource leaks.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    except Exception:
        # Cancel any remaining pending tasks before closing
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        raise
    finally:
        try:
            loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:
            pass
        loop.close()
        asyncio.set_event_loop(None)


# ── Crawl tasks ───────────────────────────────────────────────────────────────

@celery_app.task(name="src.workers.tasks.crawl_all_sources", bind=True, max_retries=2)
def crawl_all_sources(self, sources: list[str] | None = None):
    return run_async(async_crawl_all(sources))


@celery_app.task(name="src.workers.tasks.crawl_source", bind=True, max_retries=3)
def crawl_source(self, source_name: str):
    return run_async(async_crawl_source(source_name))


# ── Resume task ───────────────────────────────────────────────────────────────

@celery_app.task(name="src.workers.tasks.sync_resumes")
def sync_resumes():
    return run_async(async_sync_resumes())


# ── Expiry task ───────────────────────────────────────────────────────────────

@celery_app.task(name="src.workers.tasks.expire_old_jobs")
def expire_old_jobs():
    return run_async(async_expire_old_jobs())


# ── Verification task ─────────────────────────────────────────────────────────

@celery_app.task(
    name="src.workers.tasks.verify_pending_jobs",
    bind=True,
    max_retries=1,
    soft_time_limit=600,    # 10 minutes max
    time_limit=660,
)
def verify_pending_jobs(self, batch_size: int = 100):
    """Re-verify all PENDING_VERIFICATION jobs — runs every 30 minutes via beat."""
    try:
        return run_async(async_verify_pending(batch_size=batch_size))
    except Exception as exc:
        logger.error("verify_pending_task_failed", error=str(exc))
        raise self.retry(exc=exc, countdown=120)


# ── Link health check task ────────────────────────────────────────────────────

@celery_app.task(
    name="src.workers.tasks.link_health_check",
    bind=True,
    max_retries=1,
    soft_time_limit=900,    # 15 minutes max
    time_limit=960,
)
def link_health_check(self, batch_size: int = 200):
    """Check all VERIFIED job URLs for liveness — runs every 24 h via beat."""
    try:
        return run_async(async_link_health_check(batch_size=batch_size))
    except Exception as exc:
        logger.error("link_health_check_task_failed", error=str(exc))
        raise self.retry(exc=exc, countdown=300)
