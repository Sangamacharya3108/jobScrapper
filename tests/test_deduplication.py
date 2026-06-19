"""Tests for deduplication service — unit and DB integration."""

import uuid

import pytest

from src.models import Company, Job, JobStatus
from src.services.deduplication import (
    DeduplicationService,
    compute_dedup_hash,
    normalize_company,
    normalize_text,
)
from tests.conftest import make_company, make_job


# ── Pure unit tests ───────────────────────────────────────────────────────────

def test_normalize_text_strips_and_lowercases():
    assert normalize_text("  AI/ML Engineer  ") == "ai ml engineer"


def test_normalize_text_collapses_spaces():
    assert normalize_text("deep  learning   engineer") == "deep learning engineer"


def test_normalize_company_removes_legal_suffix():
    assert normalize_company("Google Inc.") == "google"
    assert normalize_company("Flipkart Pvt Ltd") == "flipkart"
    assert normalize_company("Amazon Corp") == "amazon"


def test_dedup_hash_is_deterministic():
    h1 = compute_dedup_hash("ML Engineer", "Google", "Bangalore", "REQ-123")
    h2 = compute_dedup_hash("ML Engineer", "Google", "Bangalore", "REQ-123")
    assert h1 == h2


def test_dedup_hash_differs_on_title_change():
    h1 = compute_dedup_hash("ML Engineer", "Google", "Bangalore", None)
    h2 = compute_dedup_hash("Data Scientist", "Google", "Bangalore", None)
    assert h1 != h2


def test_dedup_hash_differs_on_company_change():
    h1 = compute_dedup_hash("ML Engineer", "Google", "Bangalore", None)
    h2 = compute_dedup_hash("ML Engineer", "Microsoft", "Bangalore", None)
    assert h1 != h2


def test_dedup_hash_stable_across_sources():
    """Same job listed on different sources must produce same hash."""
    h1 = compute_dedup_hash("AI Engineer", "Flipkart", "Bangalore", None)
    h2 = compute_dedup_hash("AI Engineer", "Flipkart", "Bangalore", None)
    assert h1 == h2


# ── DB integration tests ──────────────────────────────────────────────────────

@pytest.mark.asyncio
class TestDeduplicationService:

    async def test_finds_exact_hash_duplicate(self, session, company):
        dedup = DeduplicationService()
        hash_val = compute_dedup_hash("ML Engineer", "TestCo", "Bangalore", None)

        job = make_job(company, title="ML Engineer")
        job.dedup_hash = hash_val
        session.add(job)
        await session.flush()

        found = await dedup.find_duplicate(
            session, "ML Engineer", "TestCo", "Bangalore", None, hash_val
        )
        assert found is not None
        assert found.id == job.id

    async def test_finds_requisition_id_duplicate(self, session, company):
        dedup = DeduplicationService()
        job = make_job(company, title="Data Scientist")
        job.requisition_id = "REQ-9999"
        session.add(job)
        await session.flush()

        found = await dedup.find_duplicate(
            session, "Data Scientist", "TestCo", None, "REQ-9999",
            compute_dedup_hash("Data Scientist", "TestCo", None, "REQ-9999"),
        )
        assert found is not None

    async def test_no_false_positive_different_company(self, session):
        dedup = DeduplicationService()
        co1 = make_company("CompanyA")
        co2 = make_company("CompanyB")
        session.add_all([co1, co2])
        await session.flush()

        job = make_job(co1, title="ML Engineer")
        session.add(job)
        await session.flush()

        hash_b = compute_dedup_hash("ML Engineer", "CompanyB", None, None)
        found = await dedup.find_duplicate(
            session, "ML Engineer", "CompanyB", None, None, hash_b
        )
        assert found is None

    async def test_no_false_positive_different_title(self, session, company):
        dedup = DeduplicationService()
        job = make_job(company, title="Backend Engineer")
        session.add(job)
        await session.flush()

        hash_val = compute_dedup_hash("Frontend Engineer", "TestCo", None, None)
        found = await dedup.find_duplicate(
            session, "Frontend Engineer", "TestCo", None, None, hash_val
        )
        assert found is None

    async def test_returns_none_for_empty_db(self, session):
        dedup = DeduplicationService()
        hash_val = compute_dedup_hash("AI Researcher", "NewCo", "Remote", "X-001")
        found = await dedup.find_duplicate(
            session, "AI Researcher", "NewCo", "Remote", "X-001", hash_val
        )
        assert found is None

    async def test_should_keep_official_prefers_ats_over_linkedin(self):
        dedup = DeduplicationService()
        co = make_company()
        existing = make_job(co, source="linkedin")
        existing.is_official = False

        assert dedup.should_keep_official(existing, "greenhouse", False) is True
        assert dedup.should_keep_official(existing, "lever", False) is True
        assert dedup.should_keep_official(existing, "linkedin", False) is False
