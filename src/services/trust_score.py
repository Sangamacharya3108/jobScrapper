"""TrustScoreEngine — compute a 0-100 trust score for a job posting.

Score factors and weights
─────────────────────────
  official_source      25 pts  — job came from a known ATS / direct company career page
  careers_page_valid   20 pts  — company has a verified careers URL we could confirm
  link_health          20 pts  — application / official URL responds with HTTP 2xx
  ats_verified         15 pts  — URL matches a known ATS domain pattern
  company_authenticity 10 pts  — existing CompanyAuthenticityScorer result
  job_age               5 pts  — posted within last 30 days
  domain_ownership      5 pts  — official URL is NOT an aggregator domain

Total max: 100 pts

Threshold guide (stored in Job.trust_score):
  ≥ 95   → Highly trusted
  80–94  → Trusted
  60–79  → Partially verified
  < 60   → Do not show by default / block auto-apply
"""

import re
from datetime import datetime, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.logging import get_logger
from src.models import Company, Job
from src.services.company_discovery import AGGREGATOR_DOMAINS, ATS_PATTERNS

logger = get_logger(__name__)

_HTTP_TIMEOUT = httpx.Timeout(12.0, connect=6.0)
_HTTP_HEADERS = {"User-Agent": "JobIntelligencePlatform/2.0 (verification-bot)"}

OFFICIAL_ATS_SOURCES = frozenset({
    "greenhouse", "lever", "ashby", "workday", "smartrecruiters",
    "bamboohr", "teamtailor", "jobvite", "icims", "oracle",
    "sap_successfactors", "freshteam", "zoho_recruit", "careerplug",
    "rippling", "workable", "breezy", "recruitee", "pinpoint", "paylocity",
})

# Job board aggregators that are NOT official company sources
AGGREGATOR_SOURCES = frozenset({
    "linkedin", "naukri", "indeed", "glassdoor", "foundit",
    "monster", "shine", "instahyre", "hirist", "cutshort", "internshala",
    "wellfound", "remoteok", "weworkremotely", "simplyhired",
})


class TrustScoreResult:
    __slots__ = (
        "score", "official_source", "careers_page_valid", "link_health",
        "ats_verified", "company_authenticity_pts", "job_age_pts",
        "domain_ownership", "breakdown",
    )

    def __init__(self, **kwargs):
        kwargs.pop("tier", None)  # computed via property, not stored in slot
        for k, v in kwargs.items():
            setattr(self, k, v)

    @property
    def tier(self) -> str:
        if self.score >= 95:
            return "highly_trusted"
        if self.score >= 80:
            return "trusted"
        if self.score >= 60:
            return "partial"
        return "unverified"


class TrustScoreEngine:
    """Compute and persist a trust score for a job posting."""

    WEIGHTS = {
        "official_source":      25,
        "careers_page_valid":   20,
        "link_health":          20,
        "ats_verified":         15,
        "company_authenticity": 10,
        "job_age":               5,
        "domain_ownership":      5,
    }

    async def score(
        self,
        session: AsyncSession,
        job: Job,
        company: Company,
    ) -> TrustScoreResult:
        """Compute trust score and write it back to job.trust_score."""
        pts: dict[str, float] = {}

        # ── 1. Official source (25 pts) ──────────────────────────────────────
        pts["official_source"] = self._score_official_source(job)

        # ── 2. Careers page valid (20 pts) ───────────────────────────────────
        pts["careers_page_valid"] = self._score_careers_page(job, company)

        # ── 3. Link health (20 pts) ──────────────────────────────────────────
        pts["link_health"] = await self._score_link_health(job)

        # ── 4. ATS verified (15 pts) ─────────────────────────────────────────
        pts["ats_verified"] = self._score_ats_verified(job)

        # ── 5. Company authenticity (10 pts) ─────────────────────────────────
        pts["company_authenticity"] = self._score_company_authenticity(company)

        # ── 6. Job age (5 pts) ───────────────────────────────────────────────
        pts["job_age"] = self._score_job_age(job)

        # ── 7. Domain ownership (5 pts) ──────────────────────────────────────
        pts["domain_ownership"] = self._score_domain_ownership(job)

        total = round(sum(pts.values()), 1)
        total = min(100.0, total)

        result = TrustScoreResult(
            score=total,
            official_source=pts["official_source"],
            careers_page_valid=pts["careers_page_valid"],
            link_health=pts["link_health"],
            ats_verified=pts["ats_verified"],
            company_authenticity_pts=pts["company_authenticity"],
            job_age_pts=pts["job_age"],
            domain_ownership=pts["domain_ownership"],
            breakdown=pts,
        )

        # Persist
        job.trust_score = total
        logger.debug(
            "trust_score_computed",
            job_id=str(job.id),
            title=job.title,
            score=total,
            tier=result.tier,
            breakdown=pts,
        )
        return result

    # ── Factor methods ────────────────────────────────────────────────────────

    def _score_official_source(self, job: Job) -> float:
        """25 pts if the job came from an official ATS source, 0 if aggregator."""
        source = (job.source or "").lower()
        if source in OFFICIAL_ATS_SOURCES:
            return self.WEIGHTS["official_source"]       # 25
        if job.is_official:
            return self.WEIGHTS["official_source"]       # 25
        # ATS URL present even if source is aggregator
        if job.ats_url and self._is_ats_url(job.ats_url or ""):
            return self.WEIGHTS["official_source"] * 0.8  # 20
        if source in AGGREGATOR_SOURCES:
            return 0.0
        # Unknown direct source — give partial credit
        return self.WEIGHTS["official_source"] * 0.4  # 10

    def _score_careers_page(self, job: Job, company: Company) -> float:
        """20 pts if the company has a confirmed careers URL."""
        w = self.WEIGHTS["careers_page_valid"]
        careers = company.official_careers_url or company.careers_url
        if careers and company.discovery_state == "found":
            return w  # 20
        if careers:
            return w * 0.75  # 15
        if company.website:
            return w * 0.25  # 5
        return 0.0

    async def _score_link_health(self, job: Job) -> float:
        """20 pts if the application URL returns HTTP 2xx/3xx."""
        w = self.WEIGHTS["link_health"]
        url = (
            job.official_job_url
            or job.official_application_url
            or job.ats_url
            or job.application_url
        )
        if not url or not url.startswith("http"):
            return 0.0

        # Trusted ATS sources — skip live check, award full points
        if self._is_ats_url(url):
            return w

        try:
            async with httpx.AsyncClient(
                timeout=_HTTP_TIMEOUT,
                follow_redirects=True,
                headers=_HTTP_HEADERS,
            ) as client:
                resp = await client.head(url)
                if resp.status_code < 400:
                    return w         # 20
                if resp.status_code == 404:
                    return 0.0
                # 4xx/5xx other than 404 — partial
                return w * 0.25     # 5
        except httpx.TimeoutException:
            # Timeout may mean the server is slow, not gone — give half
            return w * 0.5
        except Exception:
            return 0.0

    def _score_ats_verified(self, job: Job) -> float:
        """15 pts if any URL contains a known ATS domain."""
        w = self.WEIGHTS["ats_verified"]
        for url in (
            job.ats_url,
            job.official_job_url,
            job.official_application_url,
            job.application_url,
        ):
            if url and self._is_ats_url(url):
                return w  # 15
        return 0.0

    def _score_company_authenticity(self, company: Company) -> float:
        """Up to 10 pts proportional to CompanyAuthenticityScorer result."""
        w = self.WEIGHTS["company_authenticity"]
        raw = company.authenticity_score or 0.0
        return round((raw / 100.0) * w, 1)

    def _score_job_age(self, job: Job) -> float:
        """5 pts if posted within 30 days, scaled down for older postings."""
        w = self.WEIGHTS["job_age"]
        posted = job.posted_at or job.discovered_at
        if not posted:
            return w * 0.5  # unknown age — give half
        now = datetime.now(timezone.utc)
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        age_days = (now - posted).days
        if age_days <= 7:
            return w          # 5
        if age_days <= 30:
            return w * 0.8    # 4
        if age_days <= 60:
            return w * 0.4    # 2
        return 0.0

    def _score_domain_ownership(self, job: Job) -> float:
        """5 pts if the official URL is not an aggregator domain."""
        w = self.WEIGHTS["domain_ownership"]
        url = (
            job.official_job_url
            or job.official_application_url
            or job.ats_url
            or job.application_url
            or ""
        )
        if not url:
            return 0.0
        url_lower = url.lower()
        if any(agg in url_lower for agg in AGGREGATOR_DOMAINS):
            return 0.0
        return w  # 5

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _is_ats_url(self, url: str) -> bool:
        return any(
            re.search(pattern, url, re.IGNORECASE)
            for pattern in ATS_PATTERNS.values()
        )
