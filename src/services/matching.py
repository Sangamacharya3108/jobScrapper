"""Resume matching engine with ATS score, semantic similarity, and skill overlap."""

import re
import uuid
from pathlib import Path

import numpy as np
from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.logging import get_logger
from src.models import Job, MatchScore, Resume
from src.services.embeddings import EmbeddingService
from src.services.skill_extractor import SkillExtractor

logger = get_logger(__name__)
settings = get_settings()

# Resume role mapping for selection engine
RESUME_ROLE_MAP = {
    "computer vision": ["cv", "computer_vision", "vision"],
    "nlp": ["nlp", "natural_language"],
    "data scientist": ["data_scientist", "ds", "data_science"],
    "genai": ["genai", "generative", "llm", "rag"],
    "ml engineer": ["ml_engineer", "machine_learning", "ml"],
    "ai engineer": ["ai_engineer", "ai"],
    "deep learning": ["dl", "deep_learning"],
    "research": ["research", "intern"],
    "default": ["ai_engineer", "ml_engineer"],
}


class MatchingEngine:
    WEIGHTS = {
        "ats": 0.20,
        "semantic": 0.25,
        "skills": 0.25,
        "title": 0.15,
        "location": 0.10,
        "experience": 0.05,
    }

    def __init__(self):
        self._embeddings: EmbeddingService | None = None
        self.skill_extractor = SkillExtractor()

    @property
    def embeddings(self) -> EmbeddingService:
        if self._embeddings is None:
            self._embeddings = EmbeddingService()
        return self._embeddings

    async def score_job_against_all_resumes(
        self,
        session: AsyncSession,
        job: Job,
    ) -> list[MatchScore]:
        result = await session.execute(select(Resume).where(Resume.is_active == True))
        resumes = result.scalars().all()
        if not resumes:
            logger.warning("no_active_resumes")
            return []

        job_text = self._job_text(job)
        job_skills = set(job.required_skills or []) | set(await self.skill_extractor.extract(job_text))

        scores: list[MatchScore] = []
        best_score = 0.0
        best_match: MatchScore | None = None

        best_resume_name: str | None = None
        for resume in resumes:
            match = await self._compute_match(session, job, resume, job_text, job_skills)
            scores.append(match)
            if match.overall_score > best_score:
                best_score = match.overall_score
                best_match = match
                best_resume_name = resume.name

        if best_match:
            job.match_score = best_score
            job.selected_resume = best_resume_name

        return scores

    async def select_best_resume(self, session: AsyncSession, job: Job) -> Resume | None:
        result = await session.execute(
            select(MatchScore)
            .where(MatchScore.job_id == job.id)
            .order_by(MatchScore.overall_score.desc())
            .limit(1)
        )
        best = result.scalar_one_or_none()
        if best:
            result = await session.execute(select(Resume).where(Resume.id == best.resume_id))
            return result.scalar_one_or_none()

        # Role-based selection fallback
        role_key = self._detect_role(job.title, job.description or "")
        target_names = RESUME_ROLE_MAP.get(role_key, RESUME_ROLE_MAP["default"])

        result = await session.execute(select(Resume).where(Resume.is_active == True))
        for resume in result.scalars().all():
            if any(t in resume.name.lower() for t in target_names):
                return resume

        result = await session.execute(select(Resume).where(Resume.is_active == True).limit(1))
        return result.scalar_one_or_none()

    async def _compute_match(
        self,
        session: AsyncSession,
        job: Job,
        resume: Resume,
        job_text: str,
        job_skills: set[str],
    ) -> MatchScore:
        resume_text = resume.raw_text or ""
        resume_skills = set(resume.skills or [])

        ats_score = self._ats_score(job_text, resume_text, job_skills, resume_skills)
        semantic_score = await self.embeddings.similarity(job_text, resume_text)
        skill_score, matched, missing = self._skill_overlap(job_skills, resume_skills)
        title_score = self._title_relevance(job.title, resume.target_roles or [])
        location_score = self._location_score(job)
        experience_score = self._experience_score(job)

        overall = (
            ats_score * self.WEIGHTS["ats"]
            + semantic_score * self.WEIGHTS["semantic"]
            + skill_score * self.WEIGHTS["skills"]
            + title_score * self.WEIGHTS["title"]
            + location_score * self.WEIGHTS["location"]
            + experience_score * self.WEIGHTS["experience"]
        )

        is_recommended = overall >= settings.match_recommend_threshold
        is_auto_apply = overall >= settings.match_auto_apply_threshold

        # Upsert match score
        result = await session.execute(
            select(MatchScore).where(
                MatchScore.job_id == job.id,
                MatchScore.resume_id == resume.id,
            )
        )
        existing = result.scalar_one_or_none()

        if existing:
            existing.overall_score = overall
            existing.ats_score = ats_score
            existing.semantic_score = semantic_score
            existing.skill_overlap_score = skill_score
            existing.title_relevance_score = title_score
            existing.location_score = location_score
            existing.experience_score = experience_score
            existing.matched_skills = list(matched)
            existing.missing_skills = list(missing)
            existing.is_recommended = is_recommended
            existing.is_auto_apply = is_auto_apply
            existing.reasoning = self._build_reasoning(matched, missing, overall)
            return existing

        match = MatchScore(
            job_id=job.id,
            resume_id=resume.id,
            overall_score=round(overall, 2),
            ats_score=round(ats_score, 2),
            semantic_score=round(semantic_score, 2),
            skill_overlap_score=round(skill_score, 2),
            title_relevance_score=round(title_score, 2),
            location_score=round(location_score, 2),
            experience_score=round(experience_score, 2),
            matched_skills=list(matched),
            missing_skills=list(missing),
            is_recommended=is_recommended,
            is_auto_apply=is_auto_apply,
            reasoning=self._build_reasoning(matched, missing, overall),
        )
        session.add(match)
        return match

    def _ats_score(
        self,
        job_text: str,
        resume_text: str,
        job_skills: set[str],
        resume_skills: set[str],
    ) -> float:
        if not resume_text:
            return 0.0

        job_words = set(re.findall(r"\b\w+\b", job_text.lower()))
        resume_words = set(re.findall(r"\b\w+\b", resume_text.lower()))
        keyword_overlap = len(job_words & resume_words) / max(len(job_words), 1)

        skill_overlap = len(job_skills & resume_skills) / max(len(job_skills), 1) if job_skills else 0.5

        return min(100, (keyword_overlap * 50 + skill_overlap * 50))

    def _skill_overlap(
        self, job_skills: set[str], resume_skills: set[str]
    ) -> tuple[float, set[str], set[str]]:
        if not job_skills:
            return 70.0, resume_skills, set()

        normalized_job = {s.lower() for s in job_skills}
        normalized_resume = {s.lower() for s in resume_skills}

        matched = normalized_job & normalized_resume
        missing = normalized_job - normalized_resume

        score = (len(matched) / len(normalized_job)) * 100 if normalized_job else 70.0
        return score, matched, missing

    def _title_relevance(self, job_title: str, target_roles: list[str]) -> float:
        if not target_roles:
            return 50.0
        scores = [fuzz.partial_ratio(job_title.lower(), role.lower()) for role in target_roles]
        return max(scores) if scores else 50.0

    def _location_score(self, job: Job) -> float:
        preferred = settings.preferred_locations
        if job.is_remote:
            return 100.0 if "Remote" in preferred else 80.0

        location = (job.location or "").lower()
        for pref in preferred:
            if pref.lower() in location or location in pref.lower():
                return 100.0
        if "india" in location:
            return 90.0
        return 30.0

    def _experience_score(self, job: Job) -> float:
        if job.is_internship:
            return 100.0
        if job.experience_min is None or job.experience_min == 0:
            return 100.0
        if job.experience_min <= 2:
            return 80.0
        if job.experience_min <= 5:
            return 40.0
        return 10.0

    def _detect_role(self, title: str, description: str) -> str:
        text = f"{title} {description}".lower()
        role_keywords = {
            "computer vision": ["computer vision", "cv engineer", "image processing", "cnn"],
            "nlp": ["nlp", "natural language", "text mining", "llm"],
            "data scientist": ["data scientist", "data science", "statistic"],
            "genai": ["genai", "generative ai", "rag", "llm", "langchain"],
            "ml engineer": ["ml engineer", "machine learning engineer", "mlops"],
            "ai engineer": ["ai engineer", "artificial intelligence"],
            "deep learning": ["deep learning", "neural network"],
            "research": ["research intern", "research scientist", "phd"],
        }
        for role, keywords in role_keywords.items():
            if any(kw in text for kw in keywords):
                return role
        return "default"

    def _job_text(self, job: Job) -> str:
        parts = [job.title, job.description or "", " ".join(job.required_skills or [])]
        return " ".join(parts)

    def _build_reasoning(self, matched: set, missing: set, score: float) -> str:
        parts = [f"Overall match: {score:.1f}/100."]
        if matched:
            parts.append(f"Matched skills: {', '.join(list(matched)[:8])}.")
        if missing:
            parts.append(f"Missing skills: {', '.join(list(missing)[:5])}.")
        return " ".join(parts)
