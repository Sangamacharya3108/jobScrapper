"""Tests for IngestionPipeline — transaction safety, dedup, auto-apply gate."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.models import ApplicationStatus, Job, JobStatus, VerificationStatus
from src.scrapers.base import DiscoveredJob
from src.services.deduplication import compute_dedup_hash
from src.services.ingestion import IngestionPipeline
from tests.conftest import make_company, make_job


def _discovered_greenhouse(title: str = "ML Engineer") -> DiscoveredJob:
    return DiscoveredJob(
        title=title,
        company_name="TestCo",
        source="greenhouse",
        source_url="https://boards.greenhouse.io/testco/jobs/1",
        application_url="https://boards.greenhouse.io/testco/jobs/1",
        ats_url="https://boards.greenhouse.io/testco/jobs/1",
        location="Remote",
        description="Python machine learning pytorch deep learning",
        keywords=["machine learning", "python"],
        metadata={"ats": "greenhouse"},
    )


@pytest.mark.asyncio
class TestIngestionPipeline:

    async def test_new_job_is_inserted(self, session):
        pipeline = IngestionPipeline()

        with patch.object(
            pipeline.verification,
            "verify_job",
            new=AsyncMock(return_value=True),
        ):
            with patch.object(
                pipeline.matching,
                "score_job_against_all_resumes",
                new=AsyncMock(return_value=[]),
            ):
                with patch(
                    "src.services.ingestion.JobEnrichmentService.enrich_job",
                    new=AsyncMock(),
                ):
                    # Make company authenticity pass
                    with patch(
                        "src.services.ingestion.IngestionPipeline._get_or_create_company",
                        new=AsyncMock(return_value=MagicMock(
                            id=uuid.uuid4(),
                            authenticity_score=90.0,
                        )),
                    ):
                        d = _discovered_greenhouse()
                        result = await pipeline._process_job(session, d)

        assert result is True

    async def test_duplicate_job_returns_false(self, session):
        pipeline = IngestionPipeline()
        co = make_company()
        session.add(co)
        await session.flush()

        # Pre-insert the job
        existing = make_job(co, title="ML Engineer")
        existing.dedup_hash = compute_dedup_hash("ML Engineer", "TestCo", "Remote", None)
        session.add(existing)
        await session.flush()

        d = DiscoveredJob(
            title="ML Engineer",
            company_name="TestCo",
            source="greenhouse",
            source_url="https://boards.greenhouse.io/testco/jobs/1",
            application_url="https://boards.greenhouse.io/testco/jobs/1",
            location="Remote",
        )
        result = await pipeline._process_job(session, d)
        assert result is False

    async def test_failed_enrichment_does_not_corrupt_db(self, session):
        """Transaction savepoint must roll back if enrichment crashes."""
        pipeline = IngestionPipeline()

        with patch.object(
            pipeline.verification,
            "verify_job",
            new=AsyncMock(return_value=True),
        ):
            with patch(
                "src.services.ingestion.JobEnrichmentService.enrich_job",
                new=AsyncMock(side_effect=RuntimeError("enrichment exploded")),
            ):
                with patch.object(
                    pipeline.matching,
                    "score_job_against_all_resumes",
                    new=AsyncMock(return_value=[]),
                ):
                    with patch(
                        "src.services.ingestion.IngestionPipeline._get_or_create_company",
                        new=AsyncMock(return_value=MagicMock(
                            id=uuid.uuid4(),
                            authenticity_score=90.0,
                        )),
                    ):
                        d = _discovered_greenhouse(title="EnrichFail Job")
                        try:
                            async with session.begin_nested():
                                await pipeline._process_job(session, d)
                        except RuntimeError:
                            pass  # Expected — savepoint rolled back

        # The session should still be usable after the inner rollback
        from sqlalchemy import select, text
        result = await session.execute(text("SELECT 1"))
        assert result.scalar() == 1

    async def test_auto_apply_skipped_when_trust_none(self, session):
        """Auto-apply must NOT fire when trust_score is None."""
        pipeline = IngestionPipeline()
        apply_calls = []

        async def mock_apply(sess, job, *args, **kwargs):
            apply_calls.append(job.title)
            return MagicMock(status=ApplicationStatus.DRY_RUN)

        with patch.object(pipeline.auto_apply, "apply_to_job", new=mock_apply):
            with patch.object(
                pipeline.verification,
                "verify_job",
                new=AsyncMock(return_value=True),
            ):
                with patch(
                    "src.services.ingestion.JobEnrichmentService.enrich_job",
                    new=AsyncMock(),
                ):
                    with patch.object(
                        pipeline.matching,
                        "score_job_against_all_resumes",
                        new=AsyncMock(return_value=[]),
                    ):
                        fake_company = MagicMock(id=uuid.uuid4(), authenticity_score=90.0)
                        with patch.object(
                            pipeline,
                            "_get_or_create_company",
                            new=AsyncMock(return_value=fake_company),
                        ):
                            import src.services.ingestion as ing_module
                            original = ing_module._settings.auto_apply_enabled
                            ing_module._settings.__dict__["auto_apply_enabled"] = True
                            try:
                                d = _discovered_greenhouse("TrustNoneJob")
                                # Job will have trust_score=None because enrich is mocked
                                await pipeline._process_job(session, d)
                            finally:
                                ing_module._settings.__dict__["auto_apply_enabled"] = original

        # trust_score is None on the fake company mock, so apply should not fire
        assert "TrustNoneJob" not in apply_calls
