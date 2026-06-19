"""Experience level classification for jobs."""

import enum
import re
from dataclasses import dataclass

import httpx

from src.core.config import get_settings

settings = get_settings()


class ExperienceLevel(str, enum.Enum):
    INTERNSHIP = "internship"
    FRESHER = "fresher"           # 0-1 years
    ENTRY_LEVEL = "entry_level"   # 0-2 years
    EARLY_CAREER = "early_career" # 1-3 years
    MID_LEVEL = "mid_level"       # 3-5 years
    SENIOR = "senior"             # 5+ years
    LEAD = "lead"                 # 8+ years
    UNKNOWN = "unknown"


FRESHER_FRIENDLY = {
    ExperienceLevel.INTERNSHIP,
    ExperienceLevel.FRESHER,
    ExperienceLevel.ENTRY_LEVEL,
}

LEVEL_LABELS = {
    ExperienceLevel.INTERNSHIP: "Internship (0 yrs)",
    ExperienceLevel.FRESHER: "Fresher (0-1 yrs)",
    ExperienceLevel.ENTRY_LEVEL: "Entry Level (0-2 yrs)",
    ExperienceLevel.EARLY_CAREER: "Early Career (1-3 yrs)",
    ExperienceLevel.MID_LEVEL: "Mid Level (3-5 yrs)",
    ExperienceLevel.SENIOR: "Senior (5+ yrs)",
    ExperienceLevel.LEAD: "Lead / Principal (8+ yrs)",
    ExperienceLevel.UNKNOWN: "Not specified",
}


@dataclass
class ExperienceResult:
    level: ExperienceLevel
    min_years: int | None
    max_years: int | None
    required_years: int | None
    preferred_years: int | None
    confidence: float
    is_fresher_friendly: bool
    signals: list[str]


class ExperienceClassifier:
    INTERN_PATTERNS = [
        r"\bintern\b", r"\binternship\b", r"summer intern", r"research intern",
        r"co-?op\b", r"trainee\b",
    ]
    FRESHER_PATTERNS = [
        r"fresher", r"fresh graduate", r"new grad", r"recent graduate",
        r"0-1 year", r"0 to 1 year", r"no experience required",
        r"entry level", r"graduate engineer", r"junior\b", r"\bi\b engineer",
        r"associate ai", r"associate ml", r"engineer i\b", r"level i\b",
    ]
    SENIOR_PATTERNS = [r"\bsenior\b", r"\bsr\.?\b", r"staff engineer", r"5\+?\s*years?"]
    LEAD_PATTERNS = [r"\bprincipal\b", r"\blead\b", r"director", r"head of", r"8\+?\s*years?"]
    EARLY_PATTERNS = [
        r"engineer ii\b", r"scientist ii\b", r"analyst ii\b",
        r"mid[- ]level", r"2-4 years?", r"2\+ years?",
    ]
    MID_PATTERNS = [r"engineer iii\b", r"3-5 years?", r"4-6 years?"]

    async def classify(
        self,
        title: str,
        description: str | None = None,
        is_internship: bool = False,
        exp_min: int | None = None,
        exp_max: int | None = None,
    ) -> ExperienceResult:
        text = f"{title} {description or ''}".lower()
        signals: list[str] = []

        min_y, max_y = exp_min, exp_max
        if min_y is None:
            min_y, max_y = self._extract_years(text)

        required = min_y
        preferred = max_y

        # Internship detection
        if is_internship or any(re.search(p, text) for p in self.INTERN_PATTERNS):
            signals.append("internship_keyword")
            return ExperienceResult(
                level=ExperienceLevel.INTERNSHIP,
                min_years=0, max_years=0, required_years=0, preferred_years=0,
                confidence=0.95, is_fresher_friendly=True, signals=signals,
            )

        # Fresher explicit signals
        if any(re.search(p, text) for p in self.FRESHER_PATTERNS):
            signals.append("fresher_keyword")
            level = ExperienceLevel.FRESHER
            if min_y is not None and min_y <= 2:
                level = ExperienceLevel.ENTRY_LEVEL if min_y <= 2 and (max_y or min_y) >= 1 else ExperienceLevel.FRESHER
            return ExperienceResult(
                level=level,
                min_years=min_y or 0, max_years=max_y or 1,
                required_years=min_y or 0, preferred_years=max_y or 2,
                confidence=0.9, is_fresher_friendly=True, signals=signals,
            )

        # Year-based classification
        if min_y is not None:
            level, conf = self._level_from_years(min_y, max_y, title, text, signals)
            return ExperienceResult(
                level=level,
                min_years=min_y, max_years=max_y,
                required_years=min_y, preferred_years=max_y,
                confidence=conf,
                is_fresher_friendly=level in FRESHER_FRIENDLY,
                signals=signals,
            )

        # Title-based senior/lead
        if any(re.search(p, text) for p in self.LEAD_PATTERNS):
            signals.append("lead_title")
            return ExperienceResult(
                level=ExperienceLevel.LEAD, min_years=8, max_years=None,
                required_years=8, preferred_years=None,
                confidence=0.75, is_fresher_friendly=False, signals=signals,
            )
        if any(re.search(p, text) for p in self.SENIOR_PATTERNS):
            signals.append("senior_title")
            return ExperienceResult(
                level=ExperienceLevel.SENIOR, min_years=5, max_years=None,
                required_years=5, preferred_years=None,
                confidence=0.75, is_fresher_friendly=False, signals=signals,
            )
        if any(re.search(p, text) for p in self.MID_PATTERNS):
            signals.append("mid_title")
            return ExperienceResult(
                level=ExperienceLevel.MID_LEVEL, min_years=3, max_years=5,
                required_years=3, preferred_years=5,
                confidence=0.65, is_fresher_friendly=False, signals=signals,
            )
        if any(re.search(p, text) for p in self.EARLY_PATTERNS):
            signals.append("early_title")
            return ExperienceResult(
                level=ExperienceLevel.EARLY_CAREER, min_years=1, max_years=3,
                required_years=1, preferred_years=3,
                confidence=0.65, is_fresher_friendly=False, signals=signals,
            )

        # Generic engineer/scientist without senior markers → early career default
        if re.search(r"\b(engineer|scientist|developer|analyst)\b", title.lower()):
            if not any(re.search(p, title.lower()) for p in self.SENIOR_PATTERNS + self.LEAD_PATTERNS):
                signals.append("generic_role_title")
                return ExperienceResult(
                    level=ExperienceLevel.EARLY_CAREER, min_years=1, max_years=3,
                    required_years=1, preferred_years=3,
                    confidence=0.45, is_fresher_friendly=False, signals=signals,
                )

        # Ambiguous — try local Ollama if available
        ai_result = await self._ai_extract(title, description)
        if ai_result:
            return ai_result

        return ExperienceResult(
            level=ExperienceLevel.UNKNOWN,
            min_years=None, max_years=None, required_years=None, preferred_years=None,
            confidence=0.3, is_fresher_friendly=False, signals=["ambiguous"],
        )

    def _level_from_years(
        self, min_y: int, max_y: int | None, title: str, text: str, signals: list[str]
    ) -> tuple[ExperienceLevel, float]:
        signals.append(f"years_{min_y}_{max_y or 'plus'}")
        upper = max_y if max_y is not None else min_y

        if min_y == 0 and (max_y is None or max_y <= 1):
            return ExperienceLevel.FRESHER, 0.85
        if min_y <= 2 and upper <= 2:
            return ExperienceLevel.ENTRY_LEVEL, 0.85
        if min_y <= 3 and upper <= 3:
            return ExperienceLevel.EARLY_CAREER, 0.85
        if min_y <= 5 and upper <= 5:
            return ExperienceLevel.MID_LEVEL, 0.85
        if min_y >= 8 or any(re.search(p, text) for p in self.LEAD_PATTERNS):
            return ExperienceLevel.LEAD, 0.8
        if min_y >= 5 or any(re.search(p, text) for p in self.SENIOR_PATTERNS):
            return ExperienceLevel.SENIOR, 0.8
        return ExperienceLevel.EARLY_CAREER, 0.7

    def _extract_years(self, text: str) -> tuple[int | None, int | None]:
        patterns = [
            (r"(\d+)\s*(?:to|-)\s*(\d+)\s*(?:\+?\s*)?years?", 2),
            (r"(\d+)\+?\s*years?\s*(?:of\s*)?(?:relevant\s*)?experience", 1),
            (r"minimum\s*(?:of\s*)?(\d+)\s*years?", 1),
            (r"at least\s*(\d+)\s*years?", 1),
        ]
        for pattern, groups in patterns:
            match = re.search(pattern, text)
            if match:
                if groups == 2:
                    return int(match.group(1)), int(match.group(2))
                return int(match.group(1)), None
        return None, None

    async def _ai_extract(self, title: str, description: str | None) -> ExperienceResult | None:
        if not description or len(description) < 50:
            return None
        prompt = (
            f"Classify experience for job: {title}\n"
            f"Description excerpt: {description[:800]}\n"
            "Reply ONLY with JSON: {\"min_years\": 0, \"max_years\": 2, \"level\": \"fresher\"}\n"
            "level must be one of: internship, fresher, entry_level, early_career, mid_level, senior, lead"
        )
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{settings.ollama_base_url}/api/generate",
                    json={"model": settings.ollama_model, "prompt": prompt, "stream": False},
                )
                if resp.status_code != 200:
                    return None
                import json
                raw = resp.json().get("response", "")
                start, end = raw.find("{"), raw.rfind("}") + 1
                if start < 0:
                    return None
                data = json.loads(raw[start:end])
                level_str = data.get("level", "unknown")
                try:
                    level = ExperienceLevel(level_str)
                except ValueError:
                    level = ExperienceLevel.UNKNOWN
                min_y = data.get("min_years")
                max_y = data.get("max_years")
                return ExperienceResult(
                    level=level,
                    min_years=min_y, max_years=max_y,
                    required_years=min_y, preferred_years=max_y,
                    confidence=0.65, is_fresher_friendly=level in FRESHER_FRIENDLY,
                    signals=["ai_extracted"],
                )
        except Exception:
            return None
