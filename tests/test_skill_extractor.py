"""Tests for skill extraction."""

import pytest

from src.services.skill_extractor import SkillExtractor


@pytest.fixture
def extractor():
    return SkillExtractor()


@pytest.mark.asyncio
async def test_extract_python_ml(extractor):
    text = "We need Python, PyTorch, deep learning, and RAG experience with LLMs."
    skills = await extractor.extract(text)
    assert any("Python" in s for s in skills)
    assert any("Rag" in s or "RAG" in s.upper() for s in skills)


@pytest.mark.asyncio
async def test_extract_experience_fresher(extractor):
    text = "Looking for a fresher with 0-1 year experience in ML."
    exp_min, exp_max = extractor.extract_experience(text)
    assert exp_min is not None
    assert exp_min <= 1
