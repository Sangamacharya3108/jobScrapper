"""Tests for VerificationEngine — unit tests using mocked HTTP."""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models import JobStatus, VerificationStatus
from src.scrapers.base import DiscoveredJob
from src.services.verification import VerificationEngine
from tests.conftest import make_company, make_job


def _discovered(
    title: str = "ML Engineer",
    company: str = "TestCo",
    source: str = "greenhouse",
    application_url: str = "https://boards.greenhouse.io/testco/jobs/123",
    ats_url: str | None = "https://boards.greenhouse.io/testco/jobs/123",
) -> DiscoveredJob:
    return DiscoveredJob(
        title=title,
        company_name=company,
        source=source,
        source_url=application_url,
        application_url=application_url,
        ats_url=ats_url,
        location="Remote",
    )


class TestVerificationSteps:
    """Unit test each pipeline step in isolation."""

    def _engine(self):
        return VerificationEngine()

    @pytest.mark.asyncio
    async def test_extract_metadata_passes_with_valid_data(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = _discovered()
        passed, msg, _ = await eng._step_extract_metadata(job, d)
        assert passed is True

    @pytest.mark.asyncio
    async def test_extract_metadata_fails_missing_title(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = _discovered(title="")
        passed, msg, _ = await eng._step_extract_metadata(job, d)
        assert passed is False
        assert "title" in msg.lower() or "company" in msg.lower()

    @pytest.mark.asyncio
    async def test_extract_metadata_fails_missing_url(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = DiscoveredJob(
            title="ML Engineer",
            company_name="TestCo",
            source="greenhouse",
            source_url="",
            application_url="",
        )
        passed, msg, _ = await eng._step_extract_metadata(job, d)
        assert passed is False

    @pytest.mark.asyncio
    async def test_locate_careers_page_passes_for_greenhouse(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = _discovered(
            source="greenhouse",
            ats_url="https://boards.greenhouse.io/testco/jobs/123",
        )
        passed, msg, evidence = await eng._step_locate_careers_page(job, d)
        assert passed is True
        assert "greenhouse" in msg.lower() or evidence.get("ats") == "greenhouse"

    @pytest.mark.asyncio
    async def test_locate_careers_page_fails_for_aggregator_without_ats(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = DiscoveredJob(
            title="ML Engineer",
            company_name="TestCo",
            source="linkedin",  # aggregator
            source_url="https://linkedin.com/jobs/view/123",
            application_url="https://linkedin.com/jobs/view/123",
            ats_url=None,  # no ATS link
        )
        passed, msg, _ = await eng._step_locate_careers_page(job, d)
        assert passed is False
        assert "aggregator" in msg.lower()

    @pytest.mark.asyncio
    async def test_validate_link_rejects_url_shortener(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = DiscoveredJob(
            title="ML Engineer",
            company_name="TestCo",
            source="remoteok",
            source_url="https://bit.ly/abc123",
            application_url="https://bit.ly/abc123",
        )
        passed, msg, _ = await eng._step_validate_application_link(job, d)
        assert passed is False
        assert "shortened" in msg.lower() or "suspicious" in msg.lower()

    @pytest.mark.asyncio
    async def test_validate_link_rejects_missing_scheme(self):
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = DiscoveredJob(
            title="ML Engineer",
            company_name="TestCo",
            source="greenhouse",
            source_url="not-a-url",
            application_url="not-a-url",
        )
        passed, msg, _ = await eng._step_validate_application_link(job, d)
        assert passed is False

    @pytest.mark.asyncio
    async def test_confirm_vacancy_trusted_ats_skips_http(self):
        """Greenhouse/Lever ATS URLs should be trusted without HTTP fetch."""
        eng = self._engine()
        co = make_company()
        job = make_job(co)
        d = _discovered(
            source="greenhouse",
            ats_url="https://boards.greenhouse.io/openai/jobs/999",
        )
        # No HTTP mock needed — trusted ATS should short-circuit
        passed, msg, evidence = await eng._step_confirm_vacancy(job, d)
        assert passed is True
        assert "trusted" in msg.lower() or "ats" in msg.lower()


@pytest.mark.asyncio
class TestFullVerificationPipeline:
    """Full pipeline tests with mocked HTTP and DB."""

    async def test_greenhouse_job_verifies(self, session):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co, status=JobStatus.PENDING_VERIFICATION)
        job.verification_status = VerificationStatus.PENDING
        session.add(job)
        await session.flush()

        d = _discovered(
            source="greenhouse",
            ats_url="https://boards.greenhouse.io/testco/jobs/123",
        )

        with patch.object(
            VerificationEngine,
            "_step_confirm_vacancy",
            new=AsyncMock(
                return_value=(True, "Trusted ATS source — vacancy assumed live", {})
            ),
        ):
            with patch(
                "src.services.official_url_reconciler.OfficialURLReconciler.reconcile",
                new=AsyncMock(return_value="https://boards.greenhouse.io/testco/jobs/123"),
            ):
                with patch(
                    "src.services.trust_score.TrustScoreEngine.score",
                    new=AsyncMock(return_value=MagicMock(score=88.0, tier="trusted")),
                ):
                    eng = VerificationEngine()
                    result = await eng.verify_job(session, job, d)

        assert result is True
        assert job.status == JobStatus.VERIFIED
        assert job.verification_status == VerificationStatus.VERIFIED
        assert job.last_verified_at is not None

    async def test_linkedin_job_without_ats_is_rejected(self, session):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co, status=JobStatus.PENDING_VERIFICATION)
        job.verification_status = VerificationStatus.PENDING
        session.add(job)
        await session.flush()

        d = DiscoveredJob(
            title="ML Engineer",
            company_name="TestCo",
            source="linkedin",
            source_url="https://linkedin.com/jobs/view/123",
            application_url="https://linkedin.com/jobs/view/123",
            ats_url=None,
        )

        eng = VerificationEngine()
        result = await eng.verify_job(session, job, d)

        assert result is False
        assert job.status == JobStatus.REJECTED
        assert job.verification_status == VerificationStatus.FAILED

    async def test_verification_notes_are_written(self, session):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co, status=JobStatus.PENDING_VERIFICATION)
        job.verification_status = VerificationStatus.PENDING
        session.add(job)
        await session.flush()

        d = _discovered(source="greenhouse")
        with patch(
            "src.services.official_url_reconciler.OfficialURLReconciler.reconcile",
            new=AsyncMock(return_value=None),
        ):
            with patch(
                "src.services.trust_score.TrustScoreEngine.score",
                new=AsyncMock(return_value=MagicMock(score=75.0)),
            ):
                eng = VerificationEngine()
                await eng.verify_job(session, job, d)

        assert job.verification_notes is not None
        assert len(job.verification_notes) > 0
