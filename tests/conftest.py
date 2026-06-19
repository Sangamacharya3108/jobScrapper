"""Shared pytest fixtures for all test modules."""

import asyncio
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.core.database import Base
from src.models import (
    Application,
    ApplicationStatus,
    Company,
    Job,
    JobStatus,
    MatchScore,
    Resume,
    VerificationStatus,
)


# ── In-memory SQLite engine for fast, isolated tests ─────────────────────────

@pytest.fixture(scope="session")
def event_loop():
    """Single event loop shared across the test session."""
    policy = asyncio.get_event_loop_policy()
    loop = policy.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def engine():
    """Create tables once per session in memory."""
    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session(engine) -> AsyncGenerator[AsyncSession, None]:
    """Provide a transactional session that rolls back after each test."""
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as sess:
        async with sess.begin():
            yield sess
            await sess.rollback()


# ── Model factory helpers ─────────────────────────────────────────────────────

def make_company(name: str = "TestCo", authenticity_score: float = 85.0) -> Company:
    return Company(
        id=uuid.uuid4(),
        name=name,
        normalized_name=name.lower().replace(" ", ""),
        authenticity_score=authenticity_score,
    )


def make_job(
    company: Company,
    title: str = "ML Engineer",
    source: str = "greenhouse",
    status: JobStatus = JobStatus.VERIFIED,
    verification_status: VerificationStatus = VerificationStatus.VERIFIED,
    trust_score: float | None = 88.0,
    match_score: float | None = 80.0,
    ats_url: str | None = "https://boards.greenhouse.io/testco/jobs/123",
    official_job_url: str | None = "https://boards.greenhouse.io/testco/jobs/123",
) -> Job:
    return Job(
        id=uuid.uuid4(),
        company_id=company.id,
        title=title,
        normalized_title=title.lower(),
        source=source,
        source_url="https://boards.greenhouse.io/testco/jobs/123",
        application_url=ats_url or "https://boards.greenhouse.io/testco/jobs/123",
        ats_url=ats_url,
        official_job_url=official_job_url,
        status=status,
        verification_status=verification_status,
        trust_score=trust_score,
        match_score=match_score,
        is_official=True,
        discovered_at=datetime.now(timezone.utc),
    )


def make_resume(name: str = "ml_engineer") -> Resume:
    return Resume(
        id=uuid.uuid4(),
        name=name,
        display_name=f"{name} Resume",
        file_path=f"./data/resumes/Resume_{name}.txt",
        file_hash="abc123",
        target_roles=["ML Engineer", "AI Engineer"],
        skills=["Python", "Machine Learning", "PyTorch"],
        raw_text="Python machine learning pytorch deep learning transformers",
        is_active=True,
    )


@pytest_asyncio.fixture
async def company(session) -> Company:
    co = make_company()
    session.add(co)
    await session.flush()
    return co


@pytest_asyncio.fixture
async def job(session, company) -> Job:
    j = make_job(company)
    session.add(j)
    await session.flush()
    return j


@pytest_asyncio.fixture
async def resume(session) -> Resume:
    r = make_resume()
    session.add(r)
    await session.flush()
    return r
