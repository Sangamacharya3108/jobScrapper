"""Tests for experience classification."""

import pytest

from src.services.experience_classifier import ExperienceClassifier, ExperienceLevel


@pytest.fixture
def classifier():
    return ExperienceClassifier()


@pytest.mark.asyncio
async def test_internship(classifier):
    r = await classifier.classify("AI Research Intern", "Summer internship for ML students", is_internship=True)
    assert r.level == ExperienceLevel.INTERNSHIP
    assert r.is_fresher_friendly


@pytest.mark.asyncio
async def test_fresher_keyword(classifier):
    r = await classifier.classify("Junior ML Engineer", "Freshers can apply. Python required.")
    assert r.is_fresher_friendly
    assert r.level in (ExperienceLevel.FRESHER, ExperienceLevel.ENTRY_LEVEL)


@pytest.mark.asyncio
async def test_senior(classifier):
    r = await classifier.classify("Senior Machine Learning Engineer", "5+ years experience required")
    assert r.level in (ExperienceLevel.SENIOR, ExperienceLevel.MID_LEVEL)
    assert not r.is_fresher_friendly


@pytest.mark.asyncio
async def test_zero_to_two(classifier):
    r = await classifier.classify("ML Engineer", "0-2 years of experience in Python")
    assert r.is_fresher_friendly
