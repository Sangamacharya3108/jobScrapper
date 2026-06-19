"""Crawl orchestration — works with or without Celery."""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from src.core.database import AsyncSessionLocal
from src.core.logging import get_logger
from src.models import Job, JobStatus, VerificationStatus
from src.scrapers.registry import ScraperRegistry
import src.scrapers.sources  # noqa: F401
from src.scrapers.resilience import resilient_scrape, get_all_breaker_stats, get_all_scraper_stats
from src.services.ingestion import IngestionPipeline
from src.services.resume_service import ResumeService

logger = get_logger(__name__)

_crawl_lock = asyncio.Lock()
_crawl_status: dict = {
    "running": False,
    "started_at": None,
    "completed_at": None,
    "current_source": None,
    "results": {},
    "error": None,
}


def get_crawl_status() -> dict:
    return dict(_crawl_status)


async def crawl_source(source_name: str) -> dict:
    pipeline = IngestionPipeline()
    async with AsyncSessionLocal() as session:
        log = await pipeline.run_source(session, source_name)
        await session.commit()
        return {
            "source": source_name,
            "jobs_found": log.jobs_found,
            "jobs_new": log.jobs_new,
            "jobs_updated": log.jobs_updated,
            "jobs_rejected": log.jobs_rejected,
            "status": log.status.value,
            "duration_seconds": log.duration_seconds,
        }


async def crawl_all_sources(sources: list[str] | None = None) -> dict:
    global _crawl_status

    if _crawl_status["running"]:
        return {"error": "Crawl already in progress", "status": get_crawl_status()}

    async with _crawl_lock:
        _crawl_status = {
            "running": True,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "current_source": None,
            "results": {},
            "error": None,
        }

        sources = sources or ScraperRegistry.all_sources()
        try:
            for source in sources:
                _crawl_status["current_source"] = source
                logger.info("crawl_source_start", source=source)
                try:
                    _crawl_status["results"][source] = await crawl_source(source)
                except Exception as e:
                    logger.error("crawl_source_failed", source=source, error=str(e))
                    _crawl_status["results"][source] = {"error": str(e), "status": "failed"}
        except Exception as e:
            _crawl_status["error"] = str(e)
            logger.error("crawl_all_failed", error=str(e))
        finally:
            _crawl_status["running"] = False
            _crawl_status["current_source"] = None
            _crawl_status["completed_at"] = datetime.now(timezone.utc).isoformat()

    return get_crawl_status()


def schedule_crawl(sources: list[str] | None = None) -> None:
    """Fire-and-forget background crawl in the current event loop."""
    asyncio.create_task(crawl_all_sources(sources))


async def sync_resumes() -> dict:
    service = ResumeService()
    async with AsyncSessionLocal() as session:
        resumes = await service.sync_resumes(session)
        await session.commit()
        return {"synced": len(resumes), "names": [r.name for r in resumes]}


async def expire_old_jobs() -> None:
    """Mark jobs older than 30 days as EXPIRED if no fresh signal."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(Job)
            .where(Job.discovered_at < cutoff, Job.status == JobStatus.VERIFIED)
            .values(status=JobStatus.EXPIRED)
        )
        await session.commit()


async def verify_pending_jobs(batch_size: int = 100) -> dict:
    """Re-run the verification pipeline for all PENDING_VERIFICATION jobs."""
    from sqlalchemy.orm import selectinload
    from src.services.verification import VerificationEngine

    engine = VerificationEngine()
    stats = {"attempted": 0, "verified": 0, "rejected": 0, "errors": 0}

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Job)
            .options(selectinload(Job.company))
            .where(Job.status == JobStatus.PENDING_VERIFICATION)
            .limit(batch_size)
        )
        jobs = result.scalars().all()

        for job in jobs:
            try:
                passed = await engine.reverify_job(session, job)
                stats["attempted"] += 1
                if passed:
                    stats["verified"] += 1
                else:
                    stats["rejected"] += 1
            except Exception as e:
                stats["errors"] += 1
                logger.warning("verify_pending_error", job_id=str(job.id), error=str(e))

        await session.commit()

    logger.info("verify_pending_complete", **stats)
    return stats


async def run_link_health_check(batch_size: int = 200) -> dict:
    """Run the link health monitor over all VERIFIED jobs."""
    from src.services.link_health_monitor import LinkHealthMonitor
    monitor = LinkHealthMonitor()
    return await monitor.run_batch(batch_size=batch_size)
