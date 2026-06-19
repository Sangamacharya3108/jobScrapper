"""Tests for AutoApplicationEngine safety gates.

Critical: verify that the trust_score=None bug is fixed and
that every safety condition is enforced independently.
"""

import uuid
from datetime import datetime, timezone

import pytest

from src.models import ApplicationStatus, JobStatus, VerificationStatus
from src.services.auto_apply import AutoApplicationEngine
from tests.conftest import make_company, make_job


@pytest.fixture
def engine_no_apply(monkeypatch):
    """AutoApplicationEngine with auto_apply_enabled forced off."""
    from src.core.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "auto_apply_enabled", False)
    monkeypatch.setattr(s, "auto_apply_dry_run", True)
    return AutoApplicationEngine()


class TestCheckSafety:
    """Unit tests for _check_safety — no DB required."""

    def _engine(self):
        return AutoApplicationEngine()

    def test_passes_for_clean_job(self):
        co = make_company()
        job = make_job(co, trust_score=90.0, match_score=88.0)
        job.official_job_url = "https://boards.greenhouse.io/co/jobs/1"
        assert self._engine()._check_safety(job) is None

    def test_rejects_expired_job(self):
        co = make_company()
        job = make_job(co, status=JobStatus.EXPIRED)
        result = self._engine()._check_safety(job)
        assert result is not None
        assert "expired" in result.lower()

    def test_rejects_rejected_job(self):
        co = make_company()
        job = make_job(co, status=JobStatus.REJECTED)
        result = self._engine()._check_safety(job)
        assert result is not None
        assert "rejected" in result.lower()

    def test_rejects_unverified_job(self):
        co = make_company()
        job = make_job(
            co,
            verification_status=VerificationStatus.PENDING,
        )
        result = self._engine()._check_safety(job)
        assert result is not None
        assert "not verified" in result.lower()

    def test_rejects_missing_official_url(self):
        co = make_company()
        job = make_job(co)
        job.official_job_url = None
        job.official_application_url = None
        result = self._engine()._check_safety(job)
        assert result is not None
        assert "official" in result.lower()

    def test_rejects_low_trust_score(self):
        co = make_company()
        job = make_job(co, trust_score=60.0)
        result = self._engine()._check_safety(job)
        assert result is not None
        assert "trust" in result.lower()

    def test_rejects_none_trust_score(self):
        """BUG FIX: trust_score=None must NOT pass the safety gate."""
        co = make_company()
        job = make_job(co, trust_score=None)
        result = self._engine()._check_safety(job)
        assert result is not None, (
            "CRITICAL: trust_score=None should be rejected, not allowed through"
        )
        assert "trust" in result.lower()

    def test_rejects_trust_score_exactly_at_threshold_minus_one(self):
        co = make_company()
        job = make_job(co, trust_score=AutoApplicationEngine.MIN_TRUST_FOR_APPLY - 0.1)
        result = self._engine()._check_safety(job)
        assert result is not None

    def test_passes_trust_score_at_threshold(self):
        co = make_company()
        job = make_job(
            co,
            trust_score=AutoApplicationEngine.MIN_TRUST_FOR_APPLY,
            official_job_url="https://boards.greenhouse.io/co/jobs/1",
        )
        assert self._engine()._check_safety(job) is None


@pytest.mark.asyncio
class TestApplyToJob:
    """Integration tests — require DB session."""

    async def test_skips_unverified_job(self, session, company):
        job = make_job(
            company,
            verification_status=VerificationStatus.PENDING,
            status=JobStatus.PENDING_VERIFICATION,
        )
        session.add(job)
        await session.flush()

        eng = AutoApplicationEngine()
        app = await eng.apply_to_job(session, job)
        assert app.status == ApplicationStatus.SKIPPED
        assert app.error_message is not None

    async def test_skips_nil_trust_job(self, session, company):
        job = make_job(company, trust_score=None)
        session.add(job)
        await session.flush()

        eng = AutoApplicationEngine()
        app = await eng.apply_to_job(session, job)
        assert app.status == ApplicationStatus.SKIPPED

    async def test_duplicate_application_blocked(self, session, company, resume):
        from src.models import Application
        job = make_job(company)
        session.add(job)
        await session.flush()

        # First application
        first_app = Application(
            job_id=job.id,
            resume_id=resume.id,
            status=ApplicationStatus.DRY_RUN,
            is_dry_run=True,
        )
        session.add(first_app)
        await session.flush()

        # Second attempt — should detect duplicate
        eng = AutoApplicationEngine()
        app = await eng.apply_to_job(session, job)
        assert app.status in (ApplicationStatus.DUPLICATE, ApplicationStatus.SKIPPED)
