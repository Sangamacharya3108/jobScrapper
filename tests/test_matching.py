"""Tests for MatchingEngine — scoring factors and upsert logic."""

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from src.models import Job, MatchScore
from src.services.matching import MatchingEngine
from tests.conftest import make_company, make_job, make_resume


@pytest.mark.asyncio
class TestMatchingEngine:

    async def test_score_against_resumes_returns_scores(self, session, resume):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co, title="ML Engineer")
        job.description = "Python machine learning pytorch deep learning transformers"
        job.required_skills = ["Python", "Machine Learning", "PyTorch"]
        session.add(job)
        await session.flush()

        eng = MatchingEngine()
        scores = await eng.score_job_against_all_resumes(session, job)

        assert len(scores) >= 1
        for score in scores:
            assert 0 <= score.overall_score <= 100

    async def test_match_score_written_to_job(self, session, resume):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co, title="ML Engineer", match_score=None)
        job.description = "Python machine learning"
        job.required_skills = ["Python", "Machine Learning"]
        session.add(job)
        await session.flush()

        eng = MatchingEngine()
        await eng.score_job_against_all_resumes(session, job)

        assert job.match_score is not None
        assert 0 <= job.match_score <= 100

    async def test_selected_resume_written(self, session, resume):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co)
        job.description = "machine learning pytorch"
        job.required_skills = ["Machine Learning"]
        session.add(job)
        await session.flush()

        eng = MatchingEngine()
        await eng.score_job_against_all_resumes(session, job)

        assert job.selected_resume is not None

    async def test_upsert_does_not_duplicate_match_scores(self, session, resume):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co)
        job.description = "python deep learning"
        job.required_skills = ["Python"]
        session.add(job)
        await session.flush()

        eng = MatchingEngine()
        # Score twice — should upsert, not insert duplicate
        await eng.score_job_against_all_resumes(session, job)
        await eng.score_job_against_all_resumes(session, job)

        from sqlalchemy import select, func
        count = await session.scalar(
            select(func.count(MatchScore.id)).where(MatchScore.job_id == job.id)
        )
        # Should have exactly 1 score per resume, not 2
        assert count <= 1  # Only one resume in fixture

    async def test_no_resumes_returns_empty_list(self, session):
        co = make_company()
        session.add(co)
        await session.flush()

        job = make_job(co)
        session.add(job)
        await session.flush()

        eng = MatchingEngine()
        scores = await eng.score_job_against_all_resumes(session, job)
        assert scores == []

    def test_location_score_remote_preferred(self):
        eng = MatchingEngine()
        co = make_company()
        job = make_job(co)
        job.is_remote = True
        job.location = "Remote"
        score = eng._location_score(job)
        assert score >= 80.0

    def test_location_score_india_location(self):
        eng = MatchingEngine()
        co = make_company()
        job = make_job(co)
        job.is_remote = False
        job.location = "Bangalore, India"
        score = eng._location_score(job)
        assert score >= 80.0

    def test_experience_score_internship(self):
        eng = MatchingEngine()
        co = make_company()
        job = make_job(co)
        job.is_internship = True
        assert eng._experience_score(job) == 100.0

    def test_experience_score_senior_is_low(self):
        eng = MatchingEngine()
        co = make_company()
        job = make_job(co)
        job.is_internship = False
        job.experience_min = 8
        assert eng._experience_score(job) <= 10.0

    def test_skill_overlap_empty_job_skills(self):
        eng = MatchingEngine()
        score, matched, missing = eng._skill_overlap(set(), {"Python", "ML"})
        assert score == 70.0  # Default for no required skills
        assert len(missing) == 0

    def test_skill_overlap_full_match(self):
        eng = MatchingEngine()
        skills = {"python", "machine learning", "pytorch"}
        score, matched, missing = eng._skill_overlap(skills, skills)
        assert score == 100.0
        assert len(missing) == 0

    def test_skill_overlap_zero_match(self):
        eng = MatchingEngine()
        job_skills = {"java", "spring boot", "kubernetes"}
        resume_skills = {"python", "pytorch", "transformers"}
        score, matched, missing = eng._skill_overlap(job_skills, resume_skills)
        assert score == 0.0
        assert len(matched) == 0

    def test_title_relevance_exact_match(self):
        eng = MatchingEngine()
        score = eng._title_relevance("ML Engineer", ["ML Engineer", "AI Engineer"])
        assert score >= 90.0

    def test_title_relevance_no_roles(self):
        eng = MatchingEngine()
        assert eng._title_relevance("ML Engineer", []) == 50.0
