"""Extract skills and requirements from job descriptions."""

import re

from src.core.config import get_settings

settings = get_settings()

SKILL_PATTERNS = [
    r"\b(python|java|c\+\+|javascript|typescript|go|rust|scala|sql)\b",
    r"\b(machine learning|deep learning|nlp|computer vision|data science)\b",
    r"\b(pytorch|tensorflow|keras|scikit-learn|sklearn|pandas|numpy)\b",
    r"\b(cnn|rnn|lstm|transformer|bert|gpt|llm|llms|rag|langchain)\b",
    r"\b(hugging face|huggingface|open source llm|fine-tuning|fine tuning)\b",
    r"\b(fastapi|flask|django|docker|kubernetes|aws|gcp|azure)\b",
    r"\b(faiss|vector database|pinecone|weaviate|chromadb|milvus)\b",
    r"\b(spark|hadoop|airflow|dbt|etl|mlops)\b",
    r"\b(statistics|probability|linear algebra|calculus)\b",
    r"\b(tableau|power bi|matplotlib|seaborn|plotly)\b",
]


class SkillExtractor:
    async def extract(self, text: str) -> list[str]:
        if not text:
            return []

        found: set[str] = set()
        text_lower = text.lower()

        for pattern in SKILL_PATTERNS:
            for match in re.finditer(pattern, text_lower, re.I):
                found.add(match.group(1).strip().title())

        # Also check configured target skills
        for skill in settings.target_skills:
            if skill.lower() in text_lower:
                found.add(skill)

        return sorted(found)

    def extract_experience(self, text: str) -> tuple[int | None, int | None]:
        patterns = [
            r"(\d+)\+?\s*(?:to|-)\s*(\d+)\s*years?",
            r"(\d+)\+?\s*years?\s*(?:of\s*)?experience",
            r"minimum\s*(\d+)\s*years?",
        ]
        for pattern in patterns:
            match = re.search(pattern, text.lower())
            if match:
                groups = match.groups()
                if len(groups) == 2:
                    return int(groups[0]), int(groups[1])
                return int(groups[0]), None

        if "fresher" in text.lower() or "0-1 year" in text.lower():
            return 0, 1
        return None, None

    def extract_education(self, text: str) -> str | None:
        patterns = [
            r"(b\.?tech|b\.?e\.?|bachelor['']?s?\s*(?:in\s*)?\w+)",
            r"(m\.?tech|m\.?s\.?|master['']?s?\s*(?:in\s*)?\w+)",
            r"(ph\.?d\.?|doctorate)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                return match.group(1)
        return None
