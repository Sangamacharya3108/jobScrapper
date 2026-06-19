"""OfficialURLReconciler — resolve the single canonical official_job_url for a job.

Priority chain (highest → lowest):
  1. Known ATS URL (greenhouse, lever, ashby, workday, etc.)
  2. job.official_url (set by scraper when it knows the direct link)
  3. job.ats_url
  4. job.official_application_url  (set by JobEnrichmentService)
  5. job.application_url            (fallback)

Aggregator URLs (LinkedIn, Naukri, Indeed, etc.) are NEVER promoted to
official_job_url — they stay as source metadata only.

The resolved URL is written to job.official_job_url.
"""

import re
from urllib.parse import urlparse

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.logging import get_logger
from src.models import Job
from src.services.company_discovery import AGGREGATOR_DOMAINS, ATS_PATTERNS

logger = get_logger(__name__)

_HTTP_TIMEOUT = httpx.Timeout(12.0, connect=6.0)
_HTTP_HEADERS = {"User-Agent": "JobIntelligencePlatform/2.0 (official-url-resolver)"}

# Sources whose URLs are directly trustworthy without further checking
TRUSTED_SOURCES = frozenset({
    "greenhouse", "lever", "ashby", "workday", "smartrecruiters",
    "bamboohr", "teamtailor", "jobvite", "icims", "oracle",
    "sap_successfactors", "freshteam", "zoho_recruit", "careerplug",
    "rippling", "workable", "breezy", "recruitee", "pinpoint",
    "remoteok", "weworkremotely",   # pure-remote boards are semi-official
})


class OfficialURLReconciler:
    """Determine and persist the canonical official job URL."""

    async def reconcile(self, session: AsyncSession, job: Job) -> str | None:
        """Evaluate all available URLs and write the best one to job.official_job_url.

        Returns the resolved URL or None.
        """
        candidates = self._build_candidate_list(job)

        for url in candidates:
            if not url or not url.startswith("http"):
                continue
            if self._is_aggregator(url):
                continue

            # ATS domain match → highest trust, accept immediately
            if self._is_ats_url(url):
                clean = self._clean_url(url)
                job.official_job_url = clean
                logger.debug("official_url_resolved_ats", job_id=str(job.id), url=clean)
                return clean

            # Direct company source (source is a trusted scraper)
            if job.source in TRUSTED_SOURCES:
                clean = self._clean_url(url)
                job.official_job_url = clean
                logger.debug("official_url_resolved_trusted_source", job_id=str(job.id), url=clean)
                return clean

            # Verify the URL is reachable before promoting it
            if await self._is_live(url):
                clean = self._clean_url(url)
                job.official_job_url = clean
                logger.debug("official_url_resolved_live", job_id=str(job.id), url=clean)
                return clean

        # No valid official URL found
        logger.info("official_url_not_resolved", job_id=str(job.id), title=job.title)
        job.official_job_url = None
        return None

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _build_candidate_list(self, job: Job) -> list[str | None]:
        """Return ordered list of URL candidates to evaluate."""
        meta = job.metadata_ or {}
        return [
            # Highest priority — direct ATS-type URLs
            job.ats_url,
            meta.get("apply_url"),
            meta.get("ats_url"),
            # Explicitly marked official
            job.official_url,
            job.official_application_url,
            # Fallback
            job.application_url,
            job.source_url,
        ]

    def _is_ats_url(self, url: str) -> bool:
        return any(
            re.search(pattern, url, re.IGNORECASE)
            for pattern in ATS_PATTERNS.values()
        )

    def _is_aggregator(self, url: str) -> bool:
        try:
            host = urlparse(url).netloc.lower().lstrip("www.")
            return any(agg in host for agg in AGGREGATOR_DOMAINS)
        except Exception:
            return False

    def _clean_url(self, url: str) -> str:
        """Strip common tracking parameters."""
        # Remove UTM params and common referrer tokens
        tracking_params = re.compile(
            r"[?&](utm_[a-z_]+|ref|source|gh_src|lever-source|via|trk"
            r"|mcid|campaign|medium|refcheck)[^&]*",
            re.IGNORECASE,
        )
        clean = tracking_params.sub("", url)
        # Collapse trailing ? or &
        clean = re.sub(r"[?&]+$", "", clean)
        return clean.strip()

    async def _is_live(self, url: str) -> bool:
        """HEAD request to verify URL is reachable (not 404/410/5xx)."""
        try:
            async with httpx.AsyncClient(
                timeout=_HTTP_TIMEOUT,
                follow_redirects=True,
                headers=_HTTP_HEADERS,
            ) as client:
                resp = await client.head(url)
                if resp.status_code in (405, 501):
                    # Server doesn't support HEAD — try GET with streaming
                    resp = await client.get(url)
                return resp.status_code < 400
        except Exception:
            return False
