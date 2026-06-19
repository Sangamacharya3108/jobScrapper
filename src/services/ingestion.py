"""Job ingestion pipeline — scrape, deduplicate, verify, match.

Critical safety fixes applied:
- Settings resolved once at module level, not inside per-job loop
- Each job processed in its own savepoint for transaction isolation
- Auto-apply only triggers when trust_score is NOT None AND meets threshold
"""

import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.logging import get_logger
from src.models import Company, CrawlLog, CrawlStatus, Job, JobStatus, VerificationStatus
from src.scrapers.base import DiscoveredJob
from src.scrapers.registry import ScraperRegistry
from src.services.alerting import AlertService
from src.services.auto_apply import AutoApplicationEngine
from src.services.deduplication import DeduplicationService, compute_dedup_hash, normalize_company
from src.services.matching import MatchingEngine
from src.services.skill_extractor import SkillExtractor
from src.services.relevance import compute_baseline_score, is_ai_ml_relevant
from src.services.verification import VerificationEngine

logger = get_logger(__name__)
_settings = get_settings()  # Resolved once, not in per-job hot path


class IngestionPipeline:
    def __init__(self):
        self.dedup = DeduplicationService()
        self.verification = VerificationEngine()
        self.matching = MatchingEngine()
        self.skills = SkillExtractor()
        self.alerts = AlertService()
        self.auto_apply = AutoApplicationEngine()

    async def run_source(self, session: AsyncSession, source_name: str) -> CrawlLog:
        start = time.time()
        crawl_log = CrawlLog(source=source_name, status=CrawlStatus.STARTED)
        session.add(crawl_log)
        await session.flush()

        try:
            scraper = ScraperRegistry.create(source_name)
            # Use resilient wrapper: circuit breaker + retry + backoff
            from src.scrapers.resilience import resilient_scrape
            discovered_jobs = await resilient_scrape(
                source_name,
                scraper.scrape,
                max_retries=3,
                base_delay=2.0,
            )
            crawl_log.jobs_found = len(discovered_jobs)

            for discovered in discovered_jobs:
                try:
                    if not is_ai_ml_relevant(
                        discovered.title,
                        discovered.description,
                        discovered.keywords or list((discovered.metadata or {}).get("tags", [])),
                    ):
                        crawl_log.jobs_rejected += 1
                        continue

                    # Each job gets its own savepoint — failure is isolated
                    async with session.begin_nested():
                        is_new = await self._process_job(session, discovered)

                    if is_new:
                        crawl_log.jobs_new += 1
                    else:
                        crawl_log.jobs_updated += 1

                except Exception as e:
                    crawl_log.jobs_rejected += 1
                    logger.warning(
                        "job_process_failed",
                        source=source_name,
                        title=discovered.title,
                        error=str(e),
                    )

            crawl_log.status = CrawlStatus.SUCCESS
        except Exception as e:
            crawl_log.status = CrawlStatus.FAILED
            crawl_log.error_message = str(e)
            logger.error("crawl_failed", source=source_name, error=str(e))

        crawl_log.duration_seconds = time.time() - start
        crawl_log.completed_at = datetime.now(timezone.utc)
        return crawl_log

    async def _process_job(self, session: AsyncSession, discovered: DiscoveredJob) -> bool:
        """Process a single discovered job.  Returns True if it was newly inserted."""
        dedup_hash = compute_dedup_hash(
            discovered.title,
            discovered.company_name,
            discovered.location,
            discovered.requisition_id,
        )

        duplicate = await self.dedup.find_duplicate(
            session,
            discovered.title,
            discovered.company_name,
            discovered.location,
            discovered.requisition_id,
            dedup_hash,
        )

        if duplicate:
            if self.dedup.should_keep_official(duplicate, discovered.source, False):
                await self._update_job_from_discovery(session, duplicate, discovered)
            return False

        company = await self._get_or_create_company(session, discovered.company_name)
        skills = await self.skills.extract(discovered.description or discovered.title)
        exp_min, exp_max = self.skills.extract_experience(discovered.description or "")

        job = Job(
            company_id=company.id,
            title=discovered.title,
            normalized_title=discovered.title.lower().strip(),
            description=discovered.description,
            location=discovered.location,
            normalized_location=(discovered.location or "").lower(),
            is_remote=discovered.is_remote,
            is_hybrid=discovered.is_hybrid,
            is_internship=discovered.is_internship,
            visa_sponsorship=discovered.visa_sponsorship,
            experience_min=exp_min or discovered.experience_min,
            experience_max=exp_max or discovered.experience_max,
            salary_min=discovered.salary_min,
            salary_max=discovered.salary_max,
            salary_currency=discovered.salary_currency,
            employment_type=discovered.employment_type,
            source=discovered.source,
            source_url=discovered.source_url,
            application_url=discovered.application_url,
            official_url=discovered.official_url,
            ats_url=discovered.ats_url,
            external_id=discovered.external_id,
            requisition_id=discovered.requisition_id,
            posted_at=discovered.posted_at,
            required_skills=skills,
            preferred_skills=discovered.preferred_skills,
            keywords=discovered.keywords,
            dedup_hash=dedup_hash,
            status=JobStatus.PENDING_VERIFICATION,
            verification_status=VerificationStatus.PENDING,
            metadata_=discovered.metadata,
        )
        session.add(job)
        await session.flush()

        verified = await self.verification.verify_job(session, job, discovered)
        if not verified:
            return True

        from src.services.job_enrichment import JobEnrichmentService
        enricher = JobEnrichmentService()
        await enricher.enrich_job(session, job, company)

        # Reject if company authenticity below threshold
        if company.authenticity_score < 80:
            job.status = JobStatus.REJECTED
            job.verification_status = VerificationStatus.FAILED
            return True

        match_scores = await self.matching.score_job_against_all_resumes(session, job)
        best_score = max((m.overall_score for m in match_scores), default=0.0)

        if not match_scores:
            best_score = compute_baseline_score(
                job.title, job.description, job.location, job.is_remote
            )
            job.match_score = best_score

        if best_score >= 90:
            await self.alerts.notify_high_match_job(job, best_score, discovered.company_name)
        if job.is_internship:
            await self.alerts.notify_new_internship(job, discovered.company_name)

        # Auto-apply: trust_score MUST be present and meet threshold
        can_auto_apply = (
            _settings.auto_apply_enabled
            and best_score >= _settings.match_auto_apply_threshold
            and job.trust_score is not None
            and job.trust_score >= AutoApplicationEngine.MIN_TRUST_FOR_APPLY
            and job.verification_status == VerificationStatus.VERIFIED
        )
        if can_auto_apply:
            await self.auto_apply.apply_to_job(session, job)

        return True

    async def _get_or_create_company(self, session: AsyncSession, name: str) -> Company:
        normalized = normalize_company(name)
        result = await session.execute(
            select(Company).where(Company.normalized_name == normalized)
        )
        company = result.scalar_one_or_none()
        if company:
            return company

        company = Company(name=name, normalized_name=normalized)
        session.add(company)
        await session.flush()
        return company

    async def _update_job_from_discovery(
        self, session: AsyncSession, job: Job, discovered: DiscoveredJob
    ) -> None:
        job.application_url = discovered.application_url
        job.ats_url = discovered.ats_url or job.ats_url
        job.official_url = discovered.official_url or job.official_url
        job.is_official = True
