"""Job deduplication using title, company, location, and requisition ID.

Performance fix: replaced O(N) full-table fuzzy scan with indexed DB lookups.
Fuzzy matching is only done against a small candidate set filtered by company.
"""

import hashlib
import re

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.logging import get_logger
from src.models import Company, Job, JobStatus

logger = get_logger(__name__)

# Maximum candidates to fuzzy-compare per company (prevents scan explosion)
_MAX_CANDIDATES_PER_COMPANY = 50


def normalize_text(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text


def normalize_company(name: str) -> str:
    name = normalize_text(name)
    for suffix in [" inc", " ltd", " pvt", " private", " limited", " corp", " llc"]:
        name = name.replace(suffix, "")
    return name.strip()


def compute_dedup_hash(
    title: str,
    company: str,
    location: str | None,
    req_id: str | None,
) -> str:
    parts = [
        normalize_text(title),
        normalize_company(company),
        normalize_text(location or ""),
        (req_id or "").lower().strip(),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


class DeduplicationService:
    TITLE_SIMILARITY_THRESHOLD = 90
    COMPANY_SIMILARITY_THRESHOLD = 85

    async def find_duplicate(
        self,
        session: AsyncSession,
        title: str,
        company_name: str,
        location: str | None,
        requisition_id: str | None,
        dedup_hash: str,
    ) -> Job | None:
        # 1. Exact hash match — fastest, uses index
        result = await session.execute(
            select(Job).where(Job.dedup_hash == dedup_hash).limit(1)
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing

        # 2. Requisition ID match — uses index
        if requisition_id:
            result = await session.execute(
                select(Job).where(Job.requisition_id == requisition_id).limit(1)
            )
            existing = result.scalar_one_or_none()
            if existing:
                return existing

        # 3. Fuzzy match — scoped to same company via normalized_name index
        normalized_co = normalize_company(company_name)
        result = await session.execute(
            select(Job)
            .join(Company, Job.company_id == Company.id)
            .where(
                Company.normalized_name == normalized_co,
                Job.status.in_([
                    JobStatus.VERIFIED,
                    JobStatus.DISCOVERED,
                    JobStatus.PENDING_VERIFICATION,
                ]),
            )
            .limit(_MAX_CANDIDATES_PER_COMPANY)
        )
        candidates = result.scalars().all()

        norm_title = normalize_text(title)
        for candidate in candidates:
            title_score = fuzz.ratio(norm_title, normalize_text(candidate.title))
            if title_score >= self.TITLE_SIMILARITY_THRESHOLD:
                if self._locations_match(location, candidate.location):
                    return candidate

        return None

    def _locations_match(self, loc1: str | None, loc2: str | None) -> bool:
        if not loc1 or not loc2:
            return True
        n1, n2 = normalize_text(loc1), normalize_text(loc2)
        if n1 == n2:
            return True
        if "remote" in n1 and "remote" in n2:
            return True
        return fuzz.ratio(n1, n2) >= 80

    def should_keep_official(
        self, existing: Job, new_source: str, new_is_official: bool
    ) -> bool:
        if new_is_official and not existing.is_official:
            return True
        official_sources = {"greenhouse", "lever", "ashby", "workday", "company_careers"}
        if new_source in official_sources and existing.source not in official_sources:
            return True
        return False
