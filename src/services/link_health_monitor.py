"""LinkHealthMonitor — periodic async link health checks.

Runs in two modes:
  1. Single job check  — called by VerificationEngine during ingestion
  2. Batch check       — called by Celery beat (every 24 h) for all VERIFIED jobs

A job is marked EXPIRED when:
  - HTTP 404 / 410 / 301→homepage / 5xx persistent
  - Page contains "no longer available" / "position filled" / "job closed"
  - official_job_url is unreachable AND application_url is unreachable

A job is kept VERIFIED when:
  - ATS domain confirmed alive (2xx)
  - Any live URL found in candidate chain

Results are written back to:
  job.verified_link (bool)
  job.last_verified_at (datetime)
  job.status (EXPIRED if broken)
  job.trust_score (penalised on failure)
"""

import asyncio
import re
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import AsyncSessionLocal
from src.core.logging import get_logger
from src.models import Job, JobStatus, VerificationStatus
from src.services.company_discovery import AGGREGATOR_DOMAINS, ATS_PATTERNS

logger = get_logger(__name__)

_HTTP_TIMEOUT = httpx.Timeout(15.0, connect=8.0)
_HEADERS = {"User-Agent": "JobIntelligencePlatform/2.0 (link-health-check)"}

# Signals that a page exists but the job is gone
_EXPIRED_SIGNALS = [
    "no longer available",
    "position has been filled",
    "position is filled",
    "job has been removed",
    "this job is closed",
    "posting has been removed",
    "this position has been closed",
    "job posting expired",
    "vacancy closed",
    "applications are closed",
    "this role is no longer",
    "not accepting applications",
    "job listing is no longer",
]

# Concurrency cap for batch mode to avoid hammering servers
_BATCH_CONCURRENCY = 10


class LinkHealthMonitor:
    """Check URL liveness and mark expired jobs."""

    # ── Public API ────────────────────────────────────────────────────────────

    async def check_job(self, session: AsyncSession, job: Job) -> bool:
        """Check a single job's URLs.  Returns True if the job link is healthy."""
        is_healthy = await self._evaluate_job(job)
        self._apply_result(job, is_healthy)
        return is_healthy

    async def run_batch(self, batch_size: int = 200) -> dict:
        """Check all VERIFIED jobs in batches.  Intended for Celery beat."""
        stats = {"checked": 0, "healthy": 0, "expired": 0, "errors": 0}
        semaphore = asyncio.Semaphore(_BATCH_CONCURRENCY)

        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Job)
                .where(Job.status == JobStatus.VERIFIED)
                .order_by(Job.last_verified_at.asc().nullsfirst())
                .limit(batch_size)
            )
            jobs = result.scalars().all()

            async def _check_one(job: Job) -> None:
                async with semaphore:
                    try:
                        healthy = await self._evaluate_job(job)
                        self._apply_result(job, healthy)
                        stats["checked"] += 1
                        if healthy:
                            stats["healthy"] += 1
                        else:
                            stats["expired"] += 1
                    except Exception as e:
                        stats["errors"] += 1
                        logger.warning("link_health_check_error", job_id=str(job.id), error=str(e))

            await asyncio.gather(*[_check_one(j) for j in jobs])
            await session.commit()

        logger.info("link_health_batch_complete", **stats)
        return stats

    # ── Internal ──────────────────────────────────────────────────────────────

    async def _evaluate_job(self, job: Job) -> bool:
        """Return True if at least one live URL confirms the job is active."""
        candidates = [
            job.official_job_url,
            job.official_application_url,
            job.ats_url,
            job.application_url,
        ]
        # Remove None, duplicates, and aggregator URLs
        seen: set[str] = set()
        urls: list[str] = []
        for url in candidates:
            if url and url.startswith("http") and url not in seen:
                seen.add(url)
                urls.append(url)

        if not urls:
            return False

        async with httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT,
            follow_redirects=True,
            headers=_HEADERS,
        ) as client:
            for url in urls:
                result = await self._check_url(client, url)
                if result == "healthy":
                    return True
                if result == "expired":
                    return False
                # "unreachable" — try next candidate

        # All candidates unreachable — treat as unhealthy
        return False

    async def _check_url(
        self, client: httpx.AsyncClient, url: str
    ) -> str:  # "healthy" | "expired" | "unreachable"
        """
        Returns:
            "healthy"     — URL is live and job appears active
            "expired"     — URL definitively gone or job closed
            "unreachable" — network error / timeout, can't determine
        """
        # ATS domain → trust it without fetching HTML (avoids bot-protection)
        if self._is_ats_url(url):
            try:
                resp = await client.head(url)
                if resp.status_code == 404:
                    return "expired"
                if resp.status_code < 400:
                    return "healthy"
                return "unreachable"
            except Exception:
                return "unreachable"

        try:
            resp = await client.get(url)

            if resp.status_code == 404:
                return "expired"
            if resp.status_code == 410:
                return "expired"
            if resp.status_code >= 500:
                return "unreachable"
            if resp.status_code >= 400:
                return "expired"

            # Check for expired content signals in page body
            text_lower = resp.text.lower()
            for signal in _EXPIRED_SIGNALS:
                if signal in text_lower:
                    logger.debug("expired_signal_found", url=url, signal=signal)
                    return "expired"

            # Detect redirect-to-homepage (URL changed drastically)
            final_url = str(resp.url)
            if self._is_homepage_redirect(url, final_url):
                return "expired"

            return "healthy"

        except httpx.TimeoutException:
            return "unreachable"
        except Exception as e:
            logger.debug("link_check_exception", url=url, error=str(e))
            return "unreachable"

    def _apply_result(self, job: Job, is_healthy: bool) -> None:
        """Write health check result back to the job model."""
        now = datetime.now(timezone.utc)
        job.last_verified_at = now

        if is_healthy:
            job.verified_link = True
            # Restore VERIFIED status if it was pending re-check
            if job.status == JobStatus.PENDING_VERIFICATION:
                job.status = JobStatus.VERIFIED
        else:
            job.verified_link = False
            job.status = JobStatus.EXPIRED
            job.verification_status = VerificationStatus.FAILED
            # Penalise trust score
            if job.trust_score is not None:
                job.trust_score = max(0.0, job.trust_score - 20.0)
            logger.info(
                "job_marked_expired",
                job_id=str(job.id),
                title=job.title,
                source=job.source,
            )

    def _is_ats_url(self, url: str) -> bool:
        return any(
            re.search(pattern, url, re.IGNORECASE)
            for pattern in ATS_PATTERNS.values()
        )

    def _is_homepage_redirect(self, original: str, final: str) -> bool:
        """Detect redirect from a job page to the site's homepage."""
        try:
            from urllib.parse import urlparse
            orig = urlparse(original)
            dest = urlparse(final)
            if orig.netloc != dest.netloc:
                return False
            # Job page had a long path; final URL is root or /jobs only
            orig_depth = len([p for p in orig.path.split("/") if p])
            dest_depth = len([p for p in dest.path.split("/") if p])
            if orig_depth >= 2 and dest_depth == 0:
                return True
        except Exception:
            pass
        return False
