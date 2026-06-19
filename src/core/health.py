"""Production health and readiness checks.

Endpoints:
  GET /health       — liveness (is the process alive?)
  GET /ready        — readiness (are all dependencies up?)
  GET /metrics      — internal metrics snapshot
"""

import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter
from sqlalchemy import text

from src.core.config import get_settings
from src.core.database import AsyncSessionLocal
from src.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()

health_router = APIRouter(tags=["health"])

# Track startup time for uptime calculation
_startup_time = time.time()


# ── Liveness ──────────────────────────────────────────────────────────────────

@health_router.get("/health", include_in_schema=True)
async def liveness():
    """Liveness probe — returns 200 as long as the process is running."""
    return {
        "status": "healthy",
        "app": settings.app_name,
        "env": settings.app_env,
        "uptime_seconds": round(time.time() - _startup_time, 1),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ── Readiness ─────────────────────────────────────────────────────────────────

@health_router.get("/ready", include_in_schema=True)
async def readiness():
    """Readiness probe — checks all critical dependencies.

    Returns 200 if all checks pass, 503 if any fail.
    """
    from fastapi.responses import JSONResponse

    checks: dict[str, Any] = {}
    all_ok = True

    # 1. Database
    db_ok, db_detail = await _check_database()
    checks["database"] = {"ok": db_ok, "detail": db_detail}
    if not db_ok:
        all_ok = False

    # 2. Redis (optional — not fatal if use_celery=False)
    redis_ok, redis_detail = await _check_redis()
    checks["redis"] = {
        "ok": redis_ok,
        "detail": redis_detail,
        "required": settings.use_celery,
    }
    if not redis_ok and settings.use_celery:
        all_ok = False

    # 3. Embedding model
    embed_ok, embed_detail = _check_embeddings()
    checks["embeddings"] = {"ok": embed_ok, "detail": embed_detail}
    # Embeddings are optional on startup (loaded lazily)

    # 4. Data directory
    data_ok, data_detail = _check_data_directories()
    checks["data_directories"] = {"ok": data_ok, "detail": data_detail}
    if not data_ok:
        all_ok = False

    body = {
        "status": "ready" if all_ok else "not_ready",
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    status_code = 200 if all_ok else 503
    return JSONResponse(content=body, status_code=status_code)


# ── Metrics snapshot ──────────────────────────────────────────────────────────

@health_router.get("/metrics", include_in_schema=True)
async def metrics():
    """Internal metrics — job counts, scraper health, circuit breakers."""
    from sqlalchemy import func, select
    from src.models import Application, Job, JobStatus, VerificationStatus

    db_metrics: dict = {}
    try:
        async with AsyncSessionLocal() as session:
            total = await session.scalar(select(func.count(Job.id))) or 0
            verified = await session.scalar(
                select(func.count(Job.id)).where(Job.status == JobStatus.VERIFIED)
            ) or 0
            expired = await session.scalar(
                select(func.count(Job.id)).where(Job.status == JobStatus.EXPIRED)
            ) or 0
            with_trust = await session.scalar(
                select(func.count(Job.id)).where(Job.trust_score.isnot(None))
            ) or 0
            with_official_url = await session.scalar(
                select(func.count(Job.id)).where(Job.official_job_url.isnot(None))
            ) or 0
            applications = await session.scalar(
                select(func.count(Application.id))
            ) or 0

            db_metrics = {
                "total_jobs": total,
                "verified_jobs": verified,
                "expired_jobs": expired,
                "jobs_with_trust_score": with_trust,
                "jobs_with_official_url": with_official_url,
                "total_applications": applications,
                "trust_coverage_pct": round(with_trust / total * 100, 1) if total else 0,
                "official_url_coverage_pct": round(with_official_url / total * 100, 1) if total else 0,
            }
    except Exception as e:
        db_metrics = {"error": str(e)}

    # Scraper health
    from src.scrapers.resilience import get_all_breaker_stats, get_all_scraper_stats
    scraper_metrics = {
        "circuit_breakers": get_all_breaker_stats(),
        "scraper_stats": get_all_scraper_stats(),
    }

    # Crawl status
    from src.services.crawl_runner import get_crawl_status
    crawl = get_crawl_status()

    return {
        "uptime_seconds": round(time.time() - _startup_time, 1),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "database": db_metrics,
        "scrapers": scraper_metrics,
        "crawl": crawl,
    }


# ── Dependency checkers ───────────────────────────────────────────────────────

async def _check_database() -> tuple[bool, str]:
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return True, "connected"
    except Exception as e:
        return False, f"error: {e}"


async def _check_redis() -> tuple[bool, str]:
    try:
        from src.core.redis_client import get_redis
        redis = await get_redis()
        await redis.ping()
        return True, "connected"
    except Exception as e:
        return False, f"error: {e}"


def _check_embeddings() -> tuple[bool, str]:
    try:
        from src.services.embeddings import _model
        if _model is not None:
            return True, "model loaded"
        return False, "model not yet loaded (lazy init)"
    except Exception as e:
        return False, f"error: {e}"


def _check_data_directories() -> tuple[bool, str]:
    from pathlib import Path
    dirs = ["data/resumes", "data/faiss", "data/screenshots"]
    missing = []
    for d in dirs:
        p = Path(d)
        if not p.exists():
            missing.append(d)
        elif not p.is_dir():
            missing.append(f"{d} (not a directory)")
    if missing:
        return False, f"missing: {missing}"
    return True, "all directories exist"
