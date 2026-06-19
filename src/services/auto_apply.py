"""Auto-application engine using Playwright."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.logging import get_logger
from src.models import Application, ApplicationHistory, ApplicationStatus, Job, JobStatus, Resume
from src.scrapers.browser import get_browser_pool, safe_goto
from src.services.cover_letter import CoverLetterGenerator
from src.services.matching import MatchingEngine

logger = get_logger(__name__)
settings = get_settings()


class AutoApplicationEngine:
    COMMON_ANSWERS = {
        "first name": settings.user_name.split()[0] if settings.user_name else "",
        "last name": settings.user_name.split()[-1] if settings.user_name else "",
        "full name": settings.user_name,
        "email": settings.user_email,
        "phone": settings.user_phone,
        "linkedin": settings.user_linkedin,
        "github": settings.user_github,
        "website": settings.user_github,
        "authorized to work": "Yes",
        "require sponsorship": "No",
        "willing to relocate": "Yes",
        "years of experience": "0-1",
        "expected salary": "As per company standards",
        "notice period": "Immediate",
        "how did you hear": "Company Website",
    }

    def __init__(self):
        self.cover_letter_gen = CoverLetterGenerator()
        self.matching_engine = MatchingEngine()

    # ── Safety thresholds ─────────────────────────────────────────────────────
    MIN_TRUST_FOR_APPLY: float = 85.0
    MIN_MATCH_FOR_APPLY: float = 75.0

    async def apply_to_job(
        self,
        session: AsyncSession,
        job: Job,
        resume: Resume | None = None,
        force: bool = False,
    ) -> Application:
        # ── Safety gate: never apply to unverified / expired / low-trust jobs ──
        if not force:
            safety_error = self._check_safety(job)
            if safety_error:
                app = Application(
                    job_id=job.id,
                    resume_id=None,
                    status=ApplicationStatus.SKIPPED,
                    error_message=safety_error,
                )
                session.add(app)
                logger.warning(
                    "application_safety_blocked",
                    job_id=str(job.id),
                    title=job.title,
                    reason=safety_error,
                )
                return app

        # Check duplicate
        existing = await session.execute(
            select(Application).where(Application.job_id == job.id)
        )
        if existing.scalar_one_or_none() and not force:
            app = existing.scalar_one()
            app.status = ApplicationStatus.DUPLICATE
            return app

        if not resume:
            resume = await self.matching_engine.select_best_resume(session, job)
        if not resume:
            app = Application(
                job_id=job.id,
                resume_id=None,
                status=ApplicationStatus.FAILED,
                error_message="No resume available",
            )
            session.add(app)
            return app

        # Daily limit (after resume resolved — need valid resume_id for FK)
        if not force and not await self._within_daily_limit(session):
            app = Application(
                job_id=job.id,
                resume_id=resume.id,
                status=ApplicationStatus.SKIPPED,
                error_message="Daily application limit reached",
            )
            session.add(app)
            return app

        cover_letter = await self.cover_letter_gen.generate(job, resume)

        app = Application(
            job_id=job.id,
            resume_id=resume.id,
            cover_letter=cover_letter,
            is_dry_run=settings.auto_apply_dry_run or not settings.auto_apply_enabled,
            status=ApplicationStatus.PENDING,
        )
        session.add(app)
        await session.flush()

        try:
            if settings.auto_apply_dry_run or not settings.auto_apply_enabled:
                app.status = ApplicationStatus.DRY_RUN
                await self._add_history(session, app, "dry_run", {"url": job.application_url})
            else:
                success = await self._submit_application(job, resume, cover_letter, app)
                app.status = ApplicationStatus.SUBMITTED if success else ApplicationStatus.FAILED
                if success:
                    app.applied_at = datetime.now(timezone.utc)
                    job.status = JobStatus.APPLIED

            await self._add_history(session, app, "application_attempt", {
                "status": app.status.value,
                "resume": resume.name,
            })
        except Exception as e:
            app.status = ApplicationStatus.FAILED
            app.error_message = str(e)
            await self._add_history(session, app, "error", {"error": str(e)})
            logger.error("application_failed", job_id=str(job.id), error=str(e))

        return app

    def _check_safety(self, job: Job) -> str | None:
        """Return a rejection reason string if the job fails safety checks, else None."""
        from src.models import JobStatus, VerificationStatus

        # Never apply to expired jobs
        if job.status == JobStatus.EXPIRED:
            return "Job is expired"

        # Never apply to rejected jobs
        if job.status == JobStatus.REJECTED:
            return "Job was rejected during verification"

        # Never apply to unverified jobs
        if job.verification_status != VerificationStatus.VERIFIED:
            return (
                f"Job not verified (status={job.verification_status.value}). "
                "Only verified jobs can receive applications."
            )

        # Require official URL — ensures we apply to the real source
        if not job.official_job_url and not job.official_application_url:
            return "No official application URL confirmed"

        # Trust score gate — None is treated as FAILED (score not yet computed)
        if job.trust_score is None:
            return "Trust score not yet computed — run enrichment first"
        if job.trust_score < self.MIN_TRUST_FOR_APPLY:
            return (
                f"Trust score too low: {job.trust_score:.1f} "
                f"(minimum {self.MIN_TRUST_FOR_APPLY})"
            )

        return None  # All checks passed

    async def _submit_application(
        self,
        job: Job,
        resume: Resume,
        cover_letter: str,
        app: Application,
    ) -> bool:
        pool = await get_browser_pool()
        resume_path = Path(resume.file_path)

        # Always navigate to the official verified URL, never to aggregator pages
        apply_url = (
            job.official_job_url
            or job.official_application_url
            or job.ats_url
            or job.application_url
        )

        async with pool.page(persist_session=True) as page:
            await safe_goto(page, apply_url)
            await page.wait_for_timeout(2000)

            ats = job.metadata_.get("ats") if job.metadata_ else None
            if ats == "greenhouse" or "greenhouse.io" in job.application_url:
                return await self._apply_greenhouse(page, resume_path, cover_letter, app)
            if ats == "lever" or "lever.co" in job.application_url:
                return await self._apply_lever(page, resume_path, cover_letter, app)

            return await self._apply_generic(page, resume_path, cover_letter, app)

    async def _apply_greenhouse(self, page, resume_path: Path, cover_letter: str, app: Application) -> bool:
        await self._fill_common_fields(page)

        # Upload resume
        file_input = page.locator("input[type='file']").first
        if await file_input.count() > 0 and resume_path.exists():
            await file_input.set_input_files(str(resume_path))

        # Cover letter
        cover_field = page.locator("textarea[name*='cover'], #cover_letter").first
        if await cover_field.count() > 0:
            await cover_field.fill(cover_letter)

        await self._screenshot(page, app)
        submit = page.locator("input[type='submit'], button[type='submit']").first
        if await submit.count() > 0:
            await submit.click()
            await page.wait_for_timeout(3000)
            return True
        return False

    async def _apply_lever(self, page, resume_path: Path, cover_letter: str, app: Application) -> bool:
        await self._fill_common_fields(page)

        file_input = page.locator("input[type='file']").first
        if await file_input.count() > 0 and resume_path.exists():
            await file_input.set_input_files(str(resume_path))

        cover_field = page.locator("textarea[name*='comments'], textarea[name*='cover']").first
        if await cover_field.count() > 0:
            await cover_field.fill(cover_letter)

        await self._screenshot(page, app)
        submit = page.locator("button.template-btn-submit, button[type='submit']").first
        if await submit.count() > 0:
            await submit.click()
            await page.wait_for_timeout(3000)
            return True
        return False

    async def _apply_generic(self, page, resume_path: Path, cover_letter: str, app: Application) -> bool:
        await self._fill_common_fields(page)

        file_input = page.locator("input[type='file']").first
        if await file_input.count() > 0 and resume_path.exists():
            await file_input.set_input_files(str(resume_path))

        textareas = page.locator("textarea")
        if await textareas.count() > 0:
            await textareas.first.fill(cover_letter)

        await self._screenshot(page, app)
        return False  # Generic forms need manual review

    async def _fill_common_fields(self, page) -> None:
        for label, value in self.COMMON_ANSWERS.items():
            if not value:
                continue
            selectors = [
                f"input[aria-label*='{label}' i]",
                f"input[placeholder*='{label}' i]",
                f"input[name*='{label.replace(' ', '_')}' i]",
                f"label:has-text('{label}') + input",
            ]
            for sel in selectors:
                field = page.locator(sel).first
                if await field.count() > 0:
                    try:
                        await field.fill(value)
                        break
                    except Exception:
                        continue

    async def _screenshot(self, page, app: Application) -> None:
        path = Path(f"./data/screenshots/{app.id}.png")
        path.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(path))
        app.screenshot_path = str(path)

    async def _within_daily_limit(self, session: AsyncSession) -> bool:
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        result = await session.execute(
            select(func.count(Application.id)).where(
                Application.applied_at >= today_start,
                Application.status == ApplicationStatus.SUBMITTED,
            )
        )
        count = result.scalar() or 0
        return count < settings.max_applications_per_day

    async def _add_history(self, session: AsyncSession, app: Application, action: str, details: dict) -> None:
        session.add(ApplicationHistory(application_id=app.id, action=action, details=details))
