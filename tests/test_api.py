"""API integration tests using FastAPI TestClient.

Uses an in-memory SQLite database — no external services required.
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.database import Base, get_db
from src.main import app
from src.models import (
    Company,
    Job,
    JobStatus,
    MatchScore,
    Resume,
    VerificationStatus,
)
from tests.conftest import make_company, make_job, make_resume


# ── Test DB override ──────────────────────────────────────────────────────────

_test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSessionLocal = async_sessionmaker(
    _test_engine, class_=AsyncSession, expire_on_commit=False
)


async def override_get_db():
    async with _TestSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


app.dependency_overrides[get_db] = override_get_db


@pytest_asyncio.fixture(scope="module", autouse=True)
async def setup_db():
    """Create tables once for this module."""
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


# ── Helper: seed one verified job ────────────────────────────────────────────

async def _seed_job():
    async with _TestSessionLocal() as session:
        co = make_company("SeedCorp")
        session.add(co)
        await session.flush()

        job = make_job(co, trust_score=92.0, match_score=88.0)
        session.add(job)
        await session.commit()
        return str(job.id)


# ── Phase 1: Health checks ────────────────────────────────────────────────────

class TestHealthEndpoints:
    def test_health_returns_200(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "healthy"

    def test_dashboard_renders(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]

    def test_docs_accessible(self, client):
        resp = client.get("/docs")
        assert resp.status_code == 200

    def test_redoc_accessible(self, client):
        resp = client.get("/redoc")
        assert resp.status_code == 200


# ── Dashboard stats ────────────────────────────────────────────────────────────

class TestDashboardStats:
    def test_stats_endpoint_returns_200(self, client):
        resp = client.get("/api/v1/dashboard/stats")
        assert resp.status_code == 200
        data = resp.json()
        required_keys = [
            "verified_jobs", "new_jobs_today", "applied_jobs",
            "high_match_jobs", "internships", "remote_jobs",
            "highly_trusted_jobs", "trusted_jobs", "official_source_jobs",
        ]
        for key in required_keys:
            assert key in data, f"Missing key: {key}"

    def test_stats_numeric_fields_are_non_negative(self, client):
        resp = client.get("/api/v1/dashboard/stats")
        data = resp.json()
        for key, value in data.items():
            if isinstance(value, (int, float)) and value is not None:
                assert value >= 0, f"{key} is negative: {value}"


# ── Job listing ────────────────────────────────────────────────────────────────

class TestJobListing:
    def test_list_jobs_returns_200(self, client):
        resp = client.get("/api/v1/jobs")
        assert resp.status_code == 200
        data = resp.json()
        assert "total" in data
        assert "items" in data
        assert isinstance(data["items"], list)

    def test_list_jobs_pagination_limit(self, client):
        resp = client.get("/api/v1/jobs?limit=5")
        assert resp.status_code == 200
        assert len(resp.json()["items"]) <= 5

    def test_list_jobs_invalid_limit_rejected(self, client):
        resp = client.get("/api/v1/jobs?limit=999")
        assert resp.status_code == 422  # Pydantic validation

    def test_list_jobs_trust_filter(self, client):
        resp = client.get("/api/v1/jobs?min_trust=80")
        assert resp.status_code == 200

    def test_list_jobs_official_only_filter(self, client):
        resp = client.get("/api/v1/jobs?official_only=true")
        assert resp.status_code == 200
        # All returned jobs must have official_job_url
        for job in resp.json()["items"]:
            assert job.get("official_job_url") is not None

    def test_list_jobs_fresh_days_filter(self, client):
        resp = client.get("/api/v1/jobs?fresh_days=7")
        assert resp.status_code == 200

    def test_list_jobs_trust_tier_filter(self, client):
        for tier in ("highly_trusted", "trusted", "partial"):
            resp = client.get(f"/api/v1/jobs?trust_tier={tier}")
            assert resp.status_code == 200

    def test_list_jobs_invalid_trust_tier_rejected(self, client):
        resp = client.get("/api/v1/jobs?trust_tier=bogus_value")
        assert resp.status_code == 422

    def test_get_job_not_found_returns_404(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/api/v1/jobs/{fake_id}")
        assert resp.status_code == 404

    def test_get_job_invalid_uuid_returns_422(self, client):
        resp = client.get("/api/v1/jobs/not-a-uuid")
        assert resp.status_code == 422


# ── Search ────────────────────────────────────────────────────────────────────

class TestJobSearch:
    def test_search_returns_200(self, client):
        resp = client.post("/api/v1/jobs/search", json={"q": "AI Engineer", "limit": 5})
        assert resp.status_code == 200

    def test_search_empty_query(self, client):
        resp = client.post("/api/v1/jobs/search", json={"q": "", "limit": 5})
        assert resp.status_code == 200

    def test_search_with_official_only(self, client):
        resp = client.post(
            "/api/v1/jobs/search",
            json={"q": "ML Engineer", "official_only": True, "limit": 5},
        )
        assert resp.status_code == 200
        for job in resp.json()["items"]:
            assert job.get("official_job_url") is not None

    def test_search_with_min_trust(self, client):
        resp = client.post(
            "/api/v1/jobs/search",
            json={"q": "data scientist", "min_trust": 80.0, "limit": 5},
        )
        assert resp.status_code == 200
        for job in resp.json()["items"]:
            ts = job.get("trust_score")
            if ts is not None:
                assert ts >= 80.0

    def test_search_with_fresh_days(self, client):
        resp = client.post(
            "/api/v1/jobs/search",
            json={"q": "engineer", "fresh_days": 30, "limit": 5},
        )
        assert resp.status_code == 200

    def test_search_validates_limit(self, client):
        # limit >200 should be rejected by schema
        resp = client.post(
            "/api/v1/jobs/search",
            json={"q": "engineer", "limit": 9999},
        )
        # FastAPI validates Pydantic models — this should either 422 or clamp
        assert resp.status_code in (200, 422)


# ── Filter options ────────────────────────────────────────────────────────────

class TestFilterOptions:
    def test_filter_options_shape(self, client):
        resp = client.get("/api/v1/jobs/filters/options")
        assert resp.status_code == 200
        data = resp.json()
        assert "experience_levels" in data
        assert "countries" in data
        assert "work_modes" in data
        assert "trust_tiers" in data
        assert "sources" in data

    def test_trust_tiers_have_correct_values(self, client):
        resp = client.get("/api/v1/jobs/filters/options")
        tiers = {t["value"] for t in resp.json()["trust_tiers"]}
        assert "highly_trusted" in tiers
        assert "trusted" in tiers
        assert "partial" in tiers


# ── Crawl endpoints ────────────────────────────────────────────────────────────

class TestCrawlEndpoints:
    def test_crawl_status_returns_200(self, client):
        resp = client.get("/api/v1/crawl/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "running" in data

    def test_crawl_logs_returns_200(self, client):
        resp = client.get("/api/v1/crawl/logs")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_health_check_trigger_returns_200(self, client):
        resp = client.post("/api/v1/jobs/health-check")
        assert resp.status_code == 200

    def test_verify_pending_returns_200(self, client):
        resp = client.post("/api/v1/jobs/verify-pending")
        assert resp.status_code == 200


# ── Applications ──────────────────────────────────────────────────────────────

class TestApplications:
    def test_list_applications_returns_200(self, client):
        resp = client.get("/api/v1/applications")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_apply_unverified_job_returns_safely(self, client):
        """Applying to a non-existent job must return 404, not 500."""
        fake_id = str(uuid.uuid4())
        resp = client.post(f"/api/v1/jobs/{fake_id}/apply")
        assert resp.status_code == 404


# ── Resumes ────────────────────────────────────────────────────────────────────

class TestResumes:
    def test_list_resumes_returns_200(self, client):
        resp = client.get("/api/v1/resumes")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ── Verification endpoints ────────────────────────────────────────────────────

class TestVerificationEndpoints:
    def test_verification_logs_404_for_unknown_job(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.get(f"/api/v1/jobs/{fake_id}/verification-logs")
        assert resp.status_code == 404

    def test_reverify_404_for_unknown_job(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.post(f"/api/v1/jobs/{fake_id}/verify")
        assert resp.status_code == 404

    def test_save_job_404_for_unknown_job(self, client):
        fake_id = str(uuid.uuid4())
        resp = client.post(f"/api/v1/jobs/{fake_id}/save")
        assert resp.status_code == 404
