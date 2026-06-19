"""Cover letter generation using local Ollama LLM."""

import httpx

from src.core.config import get_settings
from src.core.logging import get_logger
from src.models import Job, Resume

logger = get_logger(__name__)
settings = get_settings()


class CoverLetterGenerator:
    MAX_WORDS = 250

    async def generate(
        self,
        job: Job,
        resume: Resume,
        match_reasoning: str | None = None,
        company_name: str | None = None,
    ) -> str:
        prompt = self._build_prompt(job, resume, match_reasoning, company_name)

        try:
            letter = await self._call_ollama(prompt)
            return self._trim_to_word_limit(letter)
        except Exception as e:
            logger.warning("ollama_cover_letter_failed", error=str(e))
            return self._fallback_letter(job, resume, company_name)

    def _build_prompt(
        self,
        job: Job,
        resume: Resume,
        match_reasoning: str | None,
        company_name: str | None = None,
    ) -> str:
        skills = ", ".join((resume.skills or [])[:10])
        matched = ", ".join((job.required_skills or [])[:8])
        company = company_name or "the company"

        return f"""Write a concise, human-sounding cover letter for a job application.

Rules:
- Maximum 250 words
- Reference specific AI/ML skills: Python, Machine Learning, Deep Learning, CNN, RAG, LLMs
- Mention relevant projects naturally, not as a list
- No buzzword stuffing or generic phrases like "passionate team player"
- Professional but warm tone
- Do NOT include placeholders like [Company Name] — use actual values
- Do NOT include subject line or "Dear Hiring Manager" header — start with the opening paragraph

Job Title: {job.title}
Company: {company}
Location: {job.location or 'Not specified'}
Required Skills: {matched}
My Skills: {skills}
My Target Roles: {', '.join(resume.target_roles or [])}
Match Analysis: {match_reasoning or 'Strong fit for AI/ML role'}

Write the cover letter body only:"""

    async def _call_ollama(self, prompt: str) -> str:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.7, "num_predict": 400},
                },
            )
            resp.raise_for_status()
            return resp.json().get("response", "").strip()

    def _trim_to_word_limit(self, text: str) -> str:
        words = text.split()
        if len(words) <= self.MAX_WORDS:
            return text
        return " ".join(words[: self.MAX_WORDS]) + "..."

    def _fallback_letter(self, job: Job, resume: Resume, company_name: str | None = None) -> str:
        company = company_name or "your organization"
        skills = ", ".join((resume.skills or ["Python", "Machine Learning", "Deep Learning"])[:6])
        return (
            f"I am writing to express my interest in the {job.title} position at {company}. "
            f"With hands-on experience in {skills}, I have built projects spanning CNN-based "
            f"computer vision, RAG pipelines with LLMs, and end-to-end ML workflows in Python. "
            f"My work includes fine-tuning transformer models and deploying inference pipelines "
            f"that balance accuracy with latency. I am particularly drawn to this role because it "
            f"aligns with my focus on applied AI — turning research concepts into production-ready "
            f"solutions. I would welcome the opportunity to contribute to your team's ML initiatives."
        )
