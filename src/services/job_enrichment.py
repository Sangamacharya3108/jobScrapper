"""Enrich jobs with experience, location, visa, authenticity, and link verification."""

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import Company, Job
from src.services.company_authenticity import CompanyAuthenticityScorer
from src.services.experience_classifier import ExperienceClassifier, ExperienceLevel
from src.services.location_normalizer import LocationNormalizer
from src.services.visa_detector import VisaDetector

OFFICIAL_ATS_SOURCES = {"greenhouse", "lever", "ashby", "workday", "smartrecruiters", "bamboohr"}
AGGREGATOR_DOMAINS = (
    "remoteok.com", "linkedin.com", "indeed.com", "glassdoor.com",
    "naukri.com", "foundit.in", "shine.com", "monster.com",
)
ATS_URL_PATTERNS = (
    "greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com",
    "smartrecruiters.com", "bamboohr.com", "jobvite.com",
)


class JobEnrichmentService:
    def __init__(self):
        self.experience = ExperienceClassifier()
        self.location = LocationNormalizer()
        self.visa = VisaDetector()
        self.authenticity = CompanyAuthenticityScorer()

    async def enrich_job(self, session: AsyncSession, job: Job, company: Company) -> None:
        text = job.description or job.title

        exp = await self.experience.classify(
            job.title, job.description, job.is_internship, job.experience_min, job.experience_max
        )
        job.experience_level = exp.level.value
        job.experience_min = exp.min_years if exp.min_years is not None else job.experience_min
        job.experience_max = exp.max_years if exp.max_years is not None else job.experience_max
        job.experience_required = exp.required_years
        job.experience_preferred = exp.preferred_years
        job.experience_confidence = exp.confidence
        job.is_fresher_friendly = exp.is_fresher_friendly
        job.is_internship = exp.level == ExperienceLevel.INTERNSHIP or job.is_internship

        loc = self.location.normalize(job.location, job.description)
        job.country = loc.country
        job.state = loc.state
        job.city = loc.city
        job.is_remote = loc.is_remote
        job.is_hybrid = loc.is_hybrid
        job.is_onsite = loc.is_onsite
        job.work_mode = loc.work_mode
        job.normalized_location = loc.normalized
        job.india_priority_score = loc.india_priority_score

        visa = self.visa.detect(job.title, job.description)
        if visa.visa_sponsorship is not None:
            job.visa_sponsorship = visa.visa_sponsorship
        job.relocation_support = visa.relocation_support
        job.international_accepted = visa.international_accepted

        auth = await self.authenticity.score(
            company.name, company.website, company.careers_url,
            job.ats_url, job.source, job.is_official,
        )
        company.authenticity_score = auth.score
        if job.ats_url or job.source in OFFICIAL_ATS_SOURCES:
            company.careers_url = company.careers_url or job.ats_url or job.application_url

        job.official_application_url = self._official_url(job)
        job.verified_link = bool(
            job.official_application_url
            and not self._is_aggregator(job.official_application_url)
            and await self._verify_link(job.official_application_url)
        )

        best_resume = (job.metadata_ or {}).get("best_resume")
        if best_resume:
            job.selected_resume = best_resume

    def _official_url(self, job: Job) -> str | None:
        candidates = [
            job.ats_url,
            job.official_url,
            job.application_url,
            (job.metadata_ or {}).get("apply_url"),
        ]
        for url in candidates:
            if not url or not str(url).startswith("http"):
                continue
            if self._is_aggregator(url):
                continue
            if job.source in OFFICIAL_ATS_SOURCES or self._is_ats_url(url):
                return url
            if job.is_official:
                return url
        for url in candidates:
            if url and str(url).startswith("http") and not self._is_aggregator(url):
                return url
        return None

    def _is_aggregator(self, url: str) -> bool:
        lower = url.lower()
        return any(domain in lower for domain in AGGREGATOR_DOMAINS)

    def _is_ats_url(self, url: str) -> bool:
        lower = url.lower()
        return any(domain in lower for domain in ATS_URL_PATTERNS)

    async def _verify_link(self, url: str) -> bool:
        if not url or not url.startswith("http"):
            return False
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.get(url, headers={"User-Agent": "JobDiscoveryPlatform/1.0"})
                if resp.status_code == 404:
                    return False
                if resp.status_code >= 400:
                    return False
                text = resp.text.lower()
                expired = ["no longer available", "position filled", "job closed", "posting expired"]
                if any(s in text for s in expired):
                    return False
                return True
        except Exception:
            return bool(url and any(
                d in url for d in ["greenhouse.io", "lever.co", "ashbyhq.com", "myworkdayjobs.com"]
            ))
