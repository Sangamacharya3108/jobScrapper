"""Natural language query parser for job search."""

import re
from dataclasses import dataclass, field


@dataclass
class SearchFilters:
    query: str = ""
    experience_levels: list[str] = field(default_factory=list)
    country: str | None = None
    city: str | None = None
    remote: bool | None = None
    hybrid: bool | None = None
    onsite: bool | None = None
    visa_sponsorship: bool | None = None
    fresher_friendly: bool | None = None
    india_first: bool = False
    min_score: float | None = None
    role_keywords: list[str] = field(default_factory=list)


class NaturalLanguageSearch:
    EXPERIENCE_MAP = {
        "internship": ["intern", "internship"],
        "fresher": ["fresher", "fresh graduate", "new grad", "0-1"],
        "entry_level": ["entry level", "entry-level", "0-2"],
        "early_career": ["early career", "1-3"],
        "mid_level": ["mid level", "3-5"],
        "senior": ["senior", "5+"],
        "lead": ["lead", "principal"],
    }

    ROLE_MAP = {
        "ai engineer": ["ai engineer", "artificial intelligence"],
        "ml engineer": ["ml engineer", "machine learning engineer"],
        "data scientist": ["data scientist", "data science"],
        "genai": ["genai", "generative ai", "llm", "rag"],
        "computer vision": ["computer vision", "cv engineer"],
        "nlp": ["nlp", "natural language"],
    }

    COUNTRY_MAP = {
        "india": "India", "usa": "USA", "germany": "Germany", "canada": "Canada",
        "singapore": "Singapore", "uae": "UAE", "uk": "United Kingdom",
        "australia": "Australia", "japan": "Japan", "netherlands": "Netherlands",
    }

    CITY_MAP = {
        "bangalore": "Bangalore", "bengaluru": "Bangalore", "mumbai": "Mumbai",
        "pune": "Pune", "hyderabad": "Hyderabad", "delhi": "Delhi NCR",
        "chennai": "Chennai",
    }

    def parse(self, query: str, india_first: bool = False) -> SearchFilters:
        q = query.lower().strip()
        filters = SearchFilters(query=query, india_first=india_first)

        if "remote" in q:
            filters.remote = True
        if "hybrid" in q:
            filters.hybrid = True
        if "visa" in q or "sponsorship" in q:
            filters.visa_sponsorship = True
        if "fresher" in q or "fresh graduate" in q or "entry level" in q or "entry-level" in q:
            filters.fresher_friendly = True

        for level, keywords in self.EXPERIENCE_MAP.items():
            if any(kw in q for kw in keywords):
                filters.experience_levels.append(level)

        for role, keywords in self.ROLE_MAP.items():
            if any(kw in q for kw in keywords):
                filters.role_keywords.append(role)

        # Token fallback: "AI Engineer", "ML Engineer", etc.
        if not filters.role_keywords:
            for token in ("ai", "ml", "data science", "genai", "nlp", "computer vision"):
                if token in q and ("engineer" in q or "scientist" in q or "intern" in q):
                    filters.role_keywords.append(token)

        for key, country in self.COUNTRY_MAP.items():
            if key in q:
                filters.country = country

        for key, city in self.CITY_MAP.items():
            if key in q:
                filters.city = city

        if "intern" in q and "internship" not in filters.experience_levels:
            filters.experience_levels.append("internship")

        return filters
