"""Build SQLAlchemy filters from search parameters."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import Select, or_

from src.models import Company, Job
from src.services.nl_search import SearchFilters


def apply_job_filters(
    query: Select,
    *,
    experience_levels: list[str] | None = None,
    fresher_friendly: bool | None = None,
    country: str | None = None,
    state: str | None = None,
    city: str | None = None,
    remote: bool | None = None,
    hybrid: bool | None = None,
    onsite: bool | None = None,
    visa_sponsorship: bool | None = None,
    relocation_support: bool | None = None,
    international_accepted: bool | None = None,
    min_authenticity: float = 0.0,
    verified_link_only: bool = False,
    india_first: bool = False,
    role_keywords: list[str] | None = None,
    nl_filters: SearchFilters | None = None,
    # ── Intelligence filters ──────────────────────────────────────────────────
    min_trust: float | None = None,
    official_only: bool = False,
    fresh_days: int | None = None,
    trust_tier: str | None = None,   # highly_trusted | trusted | partial
) -> Select:
    # Merge NL-parsed filters
    if nl_filters:
        experience_levels = experience_levels or nl_filters.experience_levels
        fresher_friendly = (
            fresher_friendly if fresher_friendly is not None else nl_filters.fresher_friendly
        )
        country = country or nl_filters.country
        city = city or nl_filters.city
        remote = remote if remote is not None else nl_filters.remote
        hybrid = hybrid if hybrid is not None else nl_filters.hybrid
        onsite = onsite if onsite is not None else nl_filters.onsite
        visa_sponsorship = (
            visa_sponsorship if visa_sponsorship is not None else nl_filters.visa_sponsorship
        )
        india_first = india_first or nl_filters.india_first
        role_keywords = role_keywords or nl_filters.role_keywords

    # Company authenticity floor
    if min_authenticity > 0:
        query = query.where(Company.authenticity_score >= min_authenticity)

    # Verified link gate
    if verified_link_only:
        query = query.where(Job.verified_link == True)

    # ── Intelligence filters ──────────────────────────────────────────────────
    if min_trust is not None:
        query = query.where(Job.trust_score >= min_trust)

    if official_only:
        query = query.where(Job.official_job_url.isnot(None))

    if fresh_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=fresh_days)
        query = query.where(
            or_(Job.posted_at >= cutoff, Job.discovered_at >= cutoff)
        )

    if trust_tier == "highly_trusted":
        query = query.where(Job.trust_score >= 95)
    elif trust_tier == "trusted":
        query = query.where(Job.trust_score >= 80)
    elif trust_tier == "partial":
        query = query.where(Job.trust_score >= 60, Job.trust_score < 80)

    # ── Standard filters ──────────────────────────────────────────────────────
    if experience_levels:
        query = query.where(Job.experience_level.in_(experience_levels))

    if fresher_friendly:
        query = query.where(Job.is_fresher_friendly == True)

    if country:
        query = query.where(Job.country == country)
    if state:
        query = query.where(Job.state == state)
    if city:
        query = query.where(
            or_(Job.city == city, Job.normalized_location.ilike(f"%{city}%"))
        )

    if remote is True:
        query = query.where(Job.is_remote == True)
    if hybrid is True:
        query = query.where(Job.is_hybrid == True)
    if onsite is True:
        query = query.where(Job.is_onsite == True)

    if visa_sponsorship is True:
        query = query.where(Job.visa_sponsorship == True)
    if relocation_support is True:
        query = query.where(Job.relocation_support == True)
    if international_accepted is True:
        query = query.where(Job.international_accepted == True)

    if role_keywords:
        clauses = []
        for kw in role_keywords:
            clauses.append(Job.title.ilike(f"%{kw}%"))
            for token in kw.split():
                if len(token) > 2:
                    clauses.append(Job.title.ilike(f"%{token}%"))
            clauses.append(Job.description.ilike(f"%{kw}%"))
        query = query.where(or_(*clauses))

    if india_first:
        query = query.order_by(Job.india_priority_score.desc().nullslast())

    return query
