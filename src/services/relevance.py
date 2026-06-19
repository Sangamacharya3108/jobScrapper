"""Filter jobs to AI/ML-relevant roles only."""

import re

from src.core.config import get_settings

settings = get_settings()

# Title must contain at least one of these (word-boundary aware where possible)
AI_TITLE_PATTERNS = [
    r"\bai\b", r"\bml\b", r"machine learning", r"deep learning",
    r"data scien", r"mlops", r"genai", r"generative ai", r"llm",
    r"\bnlp\b", r"natural language", r"computer vision",
    r"research intern", r"\bai intern", r"\bml intern",
    r"applied scientist", r"artificial intelligence",
    r"pytorch", r"tensorflow", r"neural network",
]

# Generic terms that need AI context (e.g. "python developer" alone is not enough)
WEAK_TITLE_ONLY = {"python", "developer", "engineer", "analyst", "intern", "software"}

EXCLUDE_TITLE_PATTERNS = [
    r"operations executive", r"customer support", r"sales",
    r"marketing", r"hr ", r"human resources", r"accountant",
    r"recruiter", r"business development", r"call center",
]


def is_ai_ml_relevant(title: str, description: str | None = None, tags: list | None = None) -> bool:
    """Return True if job appears AI/ML relevant for the target profile."""
    text = f"{title} {description or ''} {' '.join(tags or [])}".lower()

    for pattern in EXCLUDE_TITLE_PATTERNS:
        if re.search(pattern, text):
            return False

    title_lower = title.lower()
    for pattern in AI_TITLE_PATTERNS:
        if re.search(pattern, title_lower):
            return True

    # Check full text for strong AI signals
    strong_signals = [
        "machine learning", "deep learning", "data scientist", "ml engineer",
        "ai engineer", "nlp", "computer vision", "llm", "rag", "pytorch",
        "tensorflow", "transformer", "genai", "generative ai",
    ]
    if any(sig in text for sig in strong_signals):
        return True

    # Configured target titles
    for target in settings.target_titles:
        if target.lower() in title_lower or title_lower in target.lower():
            return True

    return False


def compute_baseline_score(title: str, description: str | None, location: str | None, is_remote: bool) -> float:
    """Heuristic score when no resume PDFs are loaded yet."""
    from rapidfuzz import fuzz

    score = 40.0
    title_lower = title.lower()
    text = f"{title} {description or ''}".lower()

    # Title vs target roles
    title_scores = [fuzz.partial_ratio(title_lower, t.lower()) for t in settings.target_titles]
    score += max(title_scores) * 0.25 if title_scores else 0

    # Skill keywords in description
    skill_hits = sum(1 for s in settings.target_skills if s.lower() in text)
    score += min(skill_hits * 4, 20)

    # Location preference
    if is_remote:
        score += 10
    elif location and any(p.lower() in location.lower() for p in settings.preferred_locations):
        score += 10

    # Internship bonus for fresher profile
    if "intern" in title_lower:
        score += 5

    return min(round(score, 1), 100.0)
