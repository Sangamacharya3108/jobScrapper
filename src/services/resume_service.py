"""Resume loading — supports PDF and TXT files."""

import hashlib
from pathlib import Path

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import get_settings
from src.core.logging import get_logger
from src.models import Job, JobStatus, MatchScore, Resume
from src.services.embeddings import EmbeddingService
from src.services.skill_extractor import SkillExtractor

logger = get_logger(__name__)
settings = get_settings()

RESUME_DEFINITIONS = [
    {
        "basename": "Resume_AI_Engineer",
        "name": "ai_engineer",
        "display_name": "AI Engineer Resume",
        "target_roles": ["AI Engineer", "Artificial Intelligence Engineer", "Applied AI Engineer"],
    },
    {
        "basename": "Resume_ML_Engineer",
        "name": "ml_engineer",
        "display_name": "ML Engineer Resume",
        "target_roles": ["ML Engineer", "Machine Learning Engineer", "MLOps Engineer"],
    },
    {
        "basename": "Resume_Data_Scientist",
        "name": "data_scientist",
        "display_name": "Data Scientist Resume",
        "target_roles": ["Data Scientist", "Data Analyst", "Analytics Engineer"],
    },
    {
        "basename": "Resume_GenAI",
        "name": "genai",
        "display_name": "GenAI Engineer Resume",
        "target_roles": ["GenAI Engineer", "Generative AI Engineer", "LLM Engineer", "RAG Engineer"],
    },
    {
        "basename": "Resume_CV",
        "name": "computer_vision",
        "display_name": "Computer Vision Resume",
        "target_roles": ["Computer Vision Engineer", "CV Engineer", "Image Processing Engineer"],
    },
    {
        "basename": "Resume_NLP",
        "name": "nlp",
        "display_name": "NLP Engineer Resume",
        "target_roles": ["NLP Engineer", "Natural Language Processing Engineer", "Text Mining Engineer"],
    },
]


class ResumeService:
    def __init__(self):
        self.skill_extractor = SkillExtractor()
        self._embeddings: EmbeddingService | None = None

    @property
    def embeddings(self) -> EmbeddingService:
        if self._embeddings is None:
            self._embeddings = EmbeddingService()
        return self._embeddings

    async def sync_resumes(self, session: AsyncSession) -> list[Resume]:
        resume_dir = settings.resume_dir_path
        resume_dir.mkdir(parents=True, exist_ok=True)
        synced: list[Resume] = []

        for defn in RESUME_DEFINITIONS:
            file_path = self._resolve_file(resume_dir, defn["basename"])
            if not file_path:
                logger.warning("resume_file_missing", basename=defn["basename"])
                continue
            resume = await self._upsert_resume(session, file_path, defn)
            synced.append(resume)

        return synced

    def _resolve_file(self, resume_dir: Path, basename: str) -> Path | None:
        for ext in (".pdf", ".txt"):
            path = resume_dir / f"{basename}{ext}"
            if path.exists():
                return path
        return None

    async def _upsert_resume(self, session: AsyncSession, file_path: Path, config: dict) -> Resume:
        file_hash = self._file_hash(file_path)
        raw_text = self._extract_text(file_path)
        skills = await self.skill_extractor.extract(raw_text)

        result = await session.execute(select(Resume).where(Resume.name == config["name"]))
        existing = result.scalar_one_or_none()

        if existing:
            if existing.file_hash != file_hash:
                existing.file_path = str(file_path)
                existing.file_hash = file_hash
                existing.raw_text = raw_text
                existing.skills = skills
                existing.version += 1
                self.embeddings.add_to_index(str(existing.id), raw_text)
            return existing

        resume = Resume(
            name=config["name"],
            display_name=config["display_name"],
            file_path=str(file_path),
            file_hash=file_hash,
            target_roles=config["target_roles"],
            skills=skills,
            raw_text=raw_text,
        )
        session.add(resume)
        await session.flush()
        self.embeddings.add_to_index(str(resume.id), raw_text)
        return resume

    async def rescore_all_jobs(self, session: AsyncSession) -> dict:
        from src.services.matching import MatchingEngine
        from src.services.relevance import compute_baseline_score

        matching = MatchingEngine()
        result = await session.execute(select(Job).where(Job.status == JobStatus.VERIFIED))
        jobs = result.scalars().all()

        result = await session.execute(select(Resume).where(Resume.is_active == True))
        has_resumes = bool(result.scalars().all())

        scored = 0
        for job in jobs:
            if has_resumes:
                scores = await matching.score_job_against_all_resumes(session, job)
                if scores:
                    scored += 1
            else:
                job.match_score = compute_baseline_score(
                    job.title, job.description, job.location, job.is_remote
                )
                scored += 1

        return {"jobs_scored": scored, "total_verified": len(jobs), "has_resumes": has_resumes}

    @staticmethod
    def _file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def _extract_text(path: Path) -> str:
        if path.suffix.lower() == ".txt":
            return path.read_text(encoding="utf-8")
        try:
            reader = PdfReader(str(path))
            return " ".join(page.extract_text() or "" for page in reader.pages)
        except Exception as e:
            logger.error("pdf_extract_failed", path=str(path), error=str(e))
            return ""
