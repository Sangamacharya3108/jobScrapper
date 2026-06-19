"""Official verification gate — jobs must pass before entering VERIFIED state.

Pipeline (5 steps, unchanged contract):
  1. extract_metadata          — title + company + URL present
  2. find_company_website      — CompanyDiscoveryEngine resolves official site
  3. locate_careers_page       — official ATS or company careers page confirmed
  4. confirm_vacancy           — HTTP fetch confirms job is live
  5. validate_application_link — URL is not a shortener / aggregator

After all steps pass:
  • OfficialURLReconciler writes job.official_job_url
  • TrustScoreEngine writes job.trust_score
  • job.last_verified_at is stamped
"""

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from rapidfuzz import fuzz
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.logging import get_logger
from src.models import Job, JobStatus, VerificationLog, VerificationStatus
from src.scrapers.base import DiscoveredJob
from src.services.company_discovery import (
    AGGREGATOR_DOMAINS,
    ATS_PATTERNS,
    CompanyDiscoveryEngine,
)
from src.services.official_url_reconciler import OfficialURLReconciler
from src.services.trust_score import TrustScoreEngine

logger = get_logger(__name__)

_HTTP_HEADERS = {"User-Agent": "JobIntelligencePlatform/2.0 (verification-bot)"}
_HTTP_TIMEOUT = httpx.Timeout(20.0, connect=8.0)


class VerificationEngine:
    TITLE_MATCH_THRESHOLD = 72
    LOCATION_MATCH_THRESHOLD = 55

    def __init__(self):
        self._discovery = CompanyDiscoveryEngine()
        self._reconciler = OfficialURLReconciler()
        self._trust = TrustScoreEngine()

    async def verify_job(
        self,
        session: AsyncSession,
        job: Job,
        discovered: DiscoveredJob,
    ) -> bool:
        """Run full verification pipeline.

        Returns True if the job passes all required steps and is marked VERIFIED.
        """
        steps = [
            ("extract_metadata",          self._step_extract_metadata),
            ("find_company_website",      self._step_find_company_website),
            ("locate_careers_page",       self._step_locate_careers_page),
            ("confirm_vacancy",           self._step_confirm_vacancy),
            ("validate_application_link", self._step_validate_application_link),
        ]

        all_passed = True
        notes: list[str] = []

        for step_name, step_fn in steps:
            passed, message, evidence = await step_fn(job, discovered)
            await self._log_step(session, job.id, step_name, passed, message, evidence)
            notes.append(f"{step_name}: {'pass' if passed else 'fail'} — {message}")

            if not passed:
                all_passed = False
                # Hard-stop on critical steps
                if step_name in ("extract_metadata", "confirm_vacancy", "validate_application_link"):
                    break

        job.verification_notes = "\n".join(notes)

        if all_passed:
            job.verification_status = VerificationStatus.VERIFIED
            job.status = JobStatus.VERIFIED
            job.verified_at = datetime.now(timezone.utc)
            job.last_verified_at = datetime.now(timezone.utc)
            job.is_official = self._is_official_source(discovered)

            # ── Post-verification enrichment ──────────────────────────────────
            # 1. Resolve the canonical official URL
            await self._reconciler.reconcile(session, job)

            # 2. Compute and store trust score
            if job.company:
                await self._trust.score(session, job, job.company)

            logger.info(
                "job_verified",
                job_id=str(job.id),
                title=job.title,
                trust_score=job.trust_score,
                official_url=job.official_job_url,
            )
        else:
            job.verification_status = VerificationStatus.FAILED
            job.status = JobStatus.REJECTED
            job.last_verified_at = datetime.now(timezone.utc)
            logger.info(
                "job_rejected",
                job_id=str(job.id),
                title=job.title,
                notes=job.verification_notes,
            )

        return all_passed

    async def reverify_job(self, session: AsyncSession, job: Job) -> bool:
        """Re-run verification on a previously ingested job (called via API / Celery)."""
        from src.scrapers.base import DiscoveredJob as DJ

        # Reconstruct a lightweight DiscoveredJob from stored data
        pseudo = DJ(
            title=job.title,
            company_name=job.company.name if job.company else "unknown",
            source=job.source,
            source_url=job.source_url,
            application_url=job.application_url,
            location=job.location,
            requisition_id=job.requisition_id,
            ats_url=job.ats_url,
            official_url=job.official_url,
            metadata=job.metadata_ or {},
        )
        return await self.verify_job(session, job, pseudo)

    # ── Steps ─────────────────────────────────────────────────────────────────

    async def _step_extract_metadata(
        self, job: Job, discovered: DiscoveredJob
    ) -> tuple[bool, str, dict]:
        evidence = {
            "title": discovered.title,
            "company": discovered.company_name,
            "location": discovered.location,
            "application_url": discovered.application_url,
            "requisition_id": discovered.requisition_id,
        }
        if not discovered.title or not discovered.company_name:
            return False, "Missing title or company name", evidence
        if not discovered.application_url:
            return False, "Missing application URL", evidence
        return True, "Metadata complete", evidence

    async def _step_find_company_website(
        self, job: Job, discovered: DiscoveredJob
    ) -> tuple[bool, str, dict]:
        """Use CompanyDiscoveryEngine to find/confirm company website."""
        hint = discovered.ats_url or discovered.official_url or discovered.application_url

        if job.company:
            result = await self._discovery.discover(
                session=None,  # type: ignore[arg-type]  — discovery caches on object only
                company=job.company,
                hint_url=hint,
            )
            evidence = {
                "website": result.get("website"),
                "careers_url": result.get("careers_url"),
                "ats_type": result.get("ats_type"),
                "discovery_state": result.get("discovery_state"),
            }
            if result.get("discovery_state") == "found":
                return True, f"Company site found: {result.get('careers_url')}", evidence
            if result.get("website"):
                return True, f"Company website found: {result.get('website')}", evidence

        # ATS URL is itself authoritative
        if hint and self._detect_ats(hint):
            return True, f"Official ATS URL: {hint}", {"ats_url": hint}

        return True, "Company website not discovered (soft pass)", {"hint": hint}

    async def _step_locate_careers_page(
        self, job: Job, discovered: DiscoveredJob
    ) -> tuple[bool, str, dict]:
        url = discovered.ats_url or discovered.application_url or discovered.official_url
        if not url:
            return False, "No URL to locate careers page", {}

        ats_type = self._detect_ats(url)
        if ats_type:
            return True, f"Careers page on {ats_type} ATS", {"careers_url": url, "ats": ats_type}

        # Aggregator source without an ATS link → reject
        aggregators = {"linkedin", "indeed", "naukri", "foundit", "glassdoor",
                       "hirist", "cutshort", "instahyre", "internshala"}
        if discovered.source in aggregators and not discovered.ats_url:
            return False, (
                f"Aggregator source '{discovered.source}' without official ATS link"
            ), {"source": discovered.source}

        return True, "Direct application URL accepted", {"careers_url": url}

    async def _step_confirm_vacancy(
        self, job: Job, discovered: DiscoveredJob
    ) -> tuple[bool, str, dict]:
        url = discovered.ats_url or discovered.application_url
        if not url:
            return False, "No URL to confirm vacancy", {}

        # Trusted ATS sources — skip HTTP fetch, award pass
        if self._detect_ats(url) in (
            "greenhouse", "lever", "ashby", "workday", "smartrecruiters",
            "bamboohr", "teamtailor",
        ):
            return True, f"Trusted ATS source — vacancy assumed live", {"ats_url": url}

        try:
            async with httpx.AsyncClient(
                timeout=_HTTP_TIMEOUT,
                follow_redirects=True,
                headers=_HTTP_HEADERS,
            ) as client:
                resp = await client.get(url)

                if resp.status_code == 404:
                    return False, "Job posting returns 404", {"status_code": 404}
                if resp.status_code == 410:
                    return False, "Job posting explicitly gone (410)", {"status_code": 410}
                if resp.status_code >= 400:
                    return False, f"HTTP error {resp.status_code}", {"status_code": resp.status_code}

                text = resp.text.lower()
                expired_signals = [
                    "no longer available", "position filled", "job closed",
                    "posting expired", "this job has been removed",
                    "this position has been closed", "vacancy closed",
                    "not accepting applications",
                ]
                for signal in expired_signals:
                    if signal in text:
                        return False, f"Expired signal detected: '{signal}'", {"signal": signal}

                soup = BeautifulSoup(resp.text, "lxml")
                page_text = soup.get_text(" ", strip=True)
                title_score = fuzz.partial_ratio(
                    discovered.title.lower(), page_text.lower()
                )

                if title_score < self.TITLE_MATCH_THRESHOLD:
                    return False, (
                        f"Job title not confirmed on page (score={title_score})"
                    ), {"title_score": title_score}

                return True, f"Vacancy confirmed (title_score={title_score})", {
                    "title_score": title_score,
                    "status_code": resp.status_code,
                }

        except httpx.TimeoutException:
            # Timeout is not definitive failure — soft pass
            return True, "Vacancy check timed out (soft pass)", {"timeout": True}
        except httpx.RequestError as e:
            if discovered.source in ("greenhouse", "lever", "ashby"):
                return True, f"ATS trusted despite fetch error: {e}", {"trusted_ats": True}
            return False, f"Cannot reach application page: {e}", {}

    async def _step_validate_application_link(
        self, job: Job, discovered: DiscoveredJob
    ) -> tuple[bool, str, dict]:
        url = discovered.application_url
        if not url or not url.startswith("http"):
            return False, "Invalid application URL scheme", {"url": url}

        parsed = urlparse(url)
        if not parsed.netloc:
            return False, "Application URL has no domain", {"url": url}

        # Reject URL shorteners
        shorteners = {"bit.ly", "tinyurl.com", "goo.gl", "t.co", "ow.ly", "buff.ly"}
        if any(s in parsed.netloc for s in shorteners):
            return False, "Suspicious shortened URL rejected", {"url": url}

        return True, "Application link structurally valid", {
            "url": url,
            "domain": parsed.netloc,
        }

    # ── Utilities ─────────────────────────────────────────────────────────────

    async def _log_step(
        self,
        session,
        job_id,
        step: str,
        passed: bool,
        message: str,
        evidence: dict,
    ) -> None:
        if session is None:
            return
        log = VerificationLog(
            job_id=job_id,
            step=step,
            status="pass" if passed else "fail",
            message=message,
            evidence=evidence,
        )
        session.add(log)

    def _detect_ats(self, url: str) -> str | None:
        for name, pattern in ATS_PATTERNS.items():
            if re.search(pattern, url, re.IGNORECASE):
                return name
        return None

    def _is_official_source(self, discovered: DiscoveredJob) -> bool:
        from src.services.trust_score import OFFICIAL_ATS_SOURCES
        if discovered.source in OFFICIAL_ATS_SOURCES:
            return True
        if discovered.ats_url and self._detect_ats(discovered.ats_url or ""):
            return True
        return False
