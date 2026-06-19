"""Tests for TrustScoreEngine — verify all 7 scoring factors."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from src.models import Company, Job, JobStatus, VerificationStatus
from src.services.trust_score import (
    AGGREGATOR_SOURCES,
    OFFICIAL_ATS_SOURCES,
    TrustScoreEngine,
    TrustScoreResult,
)
from tests.conftest import make_company, make_job


def _engine():
    return TrustScoreEngine()


class TestOfficialSourceFactor:
    def test_greenhouse_source_gets_full_pts(self):
        eng = _engine()
        co = make_company()
        job = make_job(co, source="greenhouse")
        pts = eng._score_official_source(job)
        assert pts == eng.WEIGHTS["official_source"]

    def test_lever_source_gets_full_pts(self):
        eng = _engine()
        co = make_company()
        job = make_job(co, source="lever")
        assert eng._score_official_source(job) == eng.WEIGHTS["official_source"]

    def test_linkedin_source_gets_zero(self):
        eng = _engine()
        co = make_company()
        job = make_job(co, source="linkedin")
        job.is_official = False
        job.ats_url = None
        assert eng._score_official_source(job) == 0.0

    def test_aggregator_with_ats_url_gets_partial(self):
        eng = _engine()
        co = make_company()
        job = make_job(co, source="linkedin")
        job.is_official = False
        job.ats_url = "https://boards.greenhouse.io/testco/jobs/123"
        pts = eng._score_official_source(job)
        assert pts > 0
        assert pts < eng.WEIGHTS["official_source"]


class TestCareersPageFactor:
    def test_confirmed_discovery_gets_full_pts(self):
        eng = _engine()
        co = make_company()
        co.official_careers_url = "https://boards.greenhouse.io/testco"
        co.discovery_state = "found"
        job = make_job(co)
        assert eng._score_careers_page(job, co) == eng.WEIGHTS["careers_page_valid"]

    def test_careers_url_without_discovery_gets_partial(self):
        eng = _engine()
        co = make_company()
        co.official_careers_url = "https://boards.greenhouse.io/testco"
        co.discovery_state = "pending"
        job = make_job(co)
        pts = eng._score_careers_page(job, co)
        assert 0 < pts < eng.WEIGHTS["careers_page_valid"]

    def test_no_careers_url_gets_zero_or_low(self):
        eng = _engine()
        co = make_company()
        co.official_careers_url = None
        co.careers_url = None
        co.website = None
        job = make_job(co)
        assert eng._score_careers_page(job, co) == 0.0


class TestATSVerifiedFactor:
    def test_greenhouse_url_in_ats_url(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.ats_url = "https://boards.greenhouse.io/testco/jobs/1"
        assert eng._score_ats_verified(job) == eng.WEIGHTS["ats_verified"]

    def test_lever_url_in_official_url(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.ats_url = None
        job.official_job_url = "https://jobs.lever.co/testco/abc"
        assert eng._score_ats_verified(job) == eng.WEIGHTS["ats_verified"]

    def test_remoteok_url_no_ats_match(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.ats_url = None
        job.official_job_url = None
        job.official_application_url = None
        job.application_url = "https://remoteok.com/jobs/123"
        assert eng._score_ats_verified(job) == 0.0


class TestCompanyAuthenticityFactor:
    def test_high_authenticity_company(self):
        eng = _engine()
        co = make_company(authenticity_score=100.0)
        job = make_job(co)
        pts = eng._score_company_authenticity(co)
        assert pts == eng.WEIGHTS["company_authenticity"]

    def test_zero_authenticity_company(self):
        eng = _engine()
        co = make_company(authenticity_score=0.0)
        job = make_job(co)
        assert eng._score_company_authenticity(co) == 0.0

    def test_partial_authenticity(self):
        eng = _engine()
        co = make_company(authenticity_score=50.0)
        pts = eng._score_company_authenticity(co)
        assert 0 < pts < eng.WEIGHTS["company_authenticity"]


class TestJobAgeFactor:
    def test_job_posted_today_gets_full_pts(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.posted_at = datetime.now(timezone.utc)
        assert eng._score_job_age(job) == eng.WEIGHTS["job_age"]

    def test_job_posted_60_days_ago_gets_reduced(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.posted_at = datetime.now(timezone.utc) - timedelta(days=60)
        pts = eng._score_job_age(job)
        assert pts < eng.WEIGHTS["job_age"]

    def test_job_posted_90_days_ago_gets_zero(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.posted_at = datetime.now(timezone.utc) - timedelta(days=90)
        assert eng._score_job_age(job) == 0.0

    def test_unknown_age_gets_half(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.posted_at = None
        job.discovered_at = None  # type: ignore
        pts = eng._score_job_age(job)
        assert pts > 0


class TestDomainOwnershipFactor:
    def test_greenhouse_url_is_not_aggregator(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.application_url = "https://boards.greenhouse.io/co/jobs/1"
        assert eng._score_domain_ownership(job) == eng.WEIGHTS["domain_ownership"]

    def test_linkedin_url_gets_zero(self):
        eng = _engine()
        co = make_company()
        job = make_job(co)
        job.official_job_url = None
        job.official_application_url = None
        job.ats_url = None
        job.application_url = "https://linkedin.com/jobs/view/123"
        assert eng._score_domain_ownership(job) == 0.0


class TestTrustScoreResult:
    def test_tier_highly_trusted(self):
        r = TrustScoreResult(
            score=96.0, official_source=25, careers_page_valid=20,
            link_health=20, ats_verified=15, company_authenticity_pts=10,
            job_age_pts=5, domain_ownership=5, breakdown={},
        )
        assert r.tier == "highly_trusted"

    def test_tier_trusted(self):
        r = TrustScoreResult(
            score=82.0, official_source=20, careers_page_valid=15,
            link_health=20, ats_verified=15, company_authenticity_pts=8,
            job_age_pts=4, domain_ownership=0, breakdown={},
        )
        assert r.tier == "trusted"

    def test_tier_partial(self):
        r = TrustScoreResult(
            score=65.0, official_source=10, careers_page_valid=15,
            link_health=20, ats_verified=0, company_authenticity_pts=10,
            job_age_pts=5, domain_ownership=5, breakdown={},
        )
        assert r.tier == "partial"

    def test_tier_unverified(self):
        r = TrustScoreResult(
            score=45.0, official_source=0, careers_page_valid=0,
            link_health=20, ats_verified=0, company_authenticity_pts=10,
            job_age_pts=5, domain_ownership=5, breakdown={},
        )
        assert r.tier == "unverified"


@pytest.mark.asyncio
class TestFullScoring:
    async def test_greenhouse_job_scores_high(self, session):
        co = make_company()
        co.official_careers_url = "https://boards.greenhouse.io/testco"
        co.discovery_state = "found"
        session.add(co)
        await session.flush()

        job = make_job(co, source="greenhouse")
        job.posted_at = datetime.now(timezone.utc)
        session.add(job)
        await session.flush()

        with patch(
            "src.services.trust_score.TrustScoreEngine._score_link_health",
            new=AsyncMock(return_value=20.0),
        ):
            eng = TrustScoreEngine()
            result = await eng.score(session, job, co)

        assert result.score >= 80.0
        assert job.trust_score == result.score
        assert result.tier in ("highly_trusted", "trusted")

    async def test_linkedin_job_scores_low(self, session):
        co = make_company(authenticity_score=25.0)
        co.official_careers_url = None
        co.discovery_state = None
        session.add(co)
        await session.flush()

        job = make_job(co, source="linkedin")
        job.is_official = False
        job.ats_url = None
        job.official_job_url = None
        job.official_application_url = None
        job.application_url = "https://linkedin.com/jobs/view/123"
        job.posted_at = datetime.now(timezone.utc) - timedelta(days=45)
        session.add(job)
        await session.flush()

        with patch(
            "src.services.trust_score.TrustScoreEngine._score_link_health",
            new=AsyncMock(return_value=0.0),
        ):
            eng = TrustScoreEngine()
            result = await eng.score(session, job, co)

        assert result.score < 60.0
        assert result.tier == "unverified"
