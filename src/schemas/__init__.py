"""Pydantic schemas for API request/response."""

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from src.models import ApplicationStatus, JobStatus, VerificationStatus


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    website: Optional[str] = None
    careers_url: Optional[str] = None
    official_careers_url: Optional[str] = None
    ats_type: Optional[str] = None
    is_verified: bool = False
    authenticity_score: float = 0.0
    discovery_state: Optional[str] = None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    location: Optional[str] = None
    normalized_location: Optional[str] = None
    country: Optional[str] = None
    state: Optional[str] = None
    city: Optional[str] = None
    is_remote: bool = False
    is_hybrid: bool = False
    is_onsite: bool = False
    work_mode: Optional[str] = None
    is_internship: bool = False
    is_fresher_friendly: bool = False
    experience_level: Optional[str] = None
    experience_min: Optional[int] = None
    experience_max: Optional[int] = None
    experience_required: Optional[int] = None
    experience_confidence: Optional[float] = None
    visa_sponsorship: Optional[bool] = None
    relocation_support: Optional[bool] = None
    international_accepted: Optional[bool] = None
    india_priority_score: Optional[float] = None
    source: str
    application_url: str
    official_application_url: Optional[str] = None
    official_url: Optional[str] = None
    # ── Verified Job Intelligence ──────────────────────────────────────────────
    official_job_url: Optional[str] = None          # canonical URL — only official sources
    trust_score: Optional[float] = None             # 0-100
    trust_tier: Optional[str] = None                # highly_trusted | trusted | partial | unverified
    verification_notes: Optional[str] = None
    last_verified_at: Optional[datetime] = None
    # ──────────────────────────────────────────────────────────────────────────
    verified_link: bool = False
    status: JobStatus
    verification_status: VerificationStatus
    match_score: Optional[float] = None
    selected_resume: Optional[str] = None
    employment_type: Optional[str] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    required_skills: list[str] = Field(default_factory=list)
    posted_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    discovered_at: datetime
    posting_age_days: Optional[int] = None          # computed field
    company: Optional[CompanyOut] = None

    @classmethod
    def model_validate(cls, obj, **kwargs):
        inst = super().model_validate(obj, **kwargs)
        # Compute trust_tier from trust_score
        if inst.trust_score is not None:
            if inst.trust_score >= 95:
                inst.trust_tier = "highly_trusted"
            elif inst.trust_score >= 80:
                inst.trust_tier = "trusted"
            elif inst.trust_score >= 60:
                inst.trust_tier = "partial"
            else:
                inst.trust_tier = "unverified"
        # Compute posting_age_days
        ref = inst.posted_at or inst.discovered_at
        if ref:
            from datetime import timezone
            now = datetime.now(timezone.utc)
            if ref.tzinfo is None:
                ref = ref.replace(tzinfo=timezone.utc)
            inst.posting_age_days = (now - ref).days
        return inst


class JobListResponse(BaseModel):
    total: int
    items: list[JobOut]


class JobSearchRequest(BaseModel):
    q: str = ""
    india_first: bool = False
    experience_levels: list[str] = Field(default_factory=list)
    fresher_friendly: bool | None = None
    country: str | None = None
    city: str | None = None
    remote: bool | None = None
    hybrid: bool | None = None
    onsite: bool | None = None
    visa_sponsorship: bool | None = None
    relocation_support: bool | None = None
    international_accepted: bool | None = None
    min_score: float | None = None
    min_trust: float | None = None                  # NEW
    verified_only: bool = True                      # NEW — default True: only VERIFIED jobs
    official_only: bool = False                     # NEW — only jobs with official_job_url
    fresh_days: int | None = None                   # NEW — posted within N days
    strict: bool = False
    limit: int = 50
    offset: int = 0


class FilterOptions(BaseModel):
    experience_levels: list[dict] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    states: list[str] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)
    work_modes: list[str] = Field(default_factory=list)
    trust_tiers: list[dict] = Field(default_factory=list)  # NEW
    sources: list[str] = Field(default_factory=list)       # NEW


class MatchScoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    resume_id: uuid.UUID
    overall_score: float
    ats_score: float
    semantic_score: float
    skill_overlap_score: float
    title_relevance_score: float
    location_score: float
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    is_recommended: bool = False
    is_auto_apply: bool = False
    reasoning: Optional[str] = None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    resume_id: Optional[uuid.UUID] = None
    status: ApplicationStatus
    is_dry_run: bool = False
    applied_at: Optional[datetime] = None
    created_at: datetime
    job: Optional[JobOut] = None


class DashboardStats(BaseModel):
    verified_jobs: int = 0
    new_jobs_today: int = 0
    applied_jobs: int = 0
    pending_applications: int = 0
    rejected_applications: int = 0
    high_match_jobs: int = 0
    internships: int = 0
    fresher_friendly_jobs: int = 0
    remote_jobs: int = 0
    visa_sponsorship_jobs: int = 0
    top_companies: list[dict] = Field(default_factory=list)
    # ── Intelligence stats ───────────────────────────────────────────────────
    highly_trusted_jobs: int = 0                    # trust_score >= 95
    trusted_jobs: int = 0                           # trust_score >= 80
    official_source_jobs: int = 0                   # official_job_url not null
    avg_trust_score: Optional[float] = None


class CrawlTriggerRequest(BaseModel):
    sources: Optional[list[str]] = None
    force: bool = False


class CrawlLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    status: str
    jobs_found: int
    jobs_new: int
    started_at: datetime
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None


class ResumeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    display_name: str
    target_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    is_active: bool = True


class AlertConfig(BaseModel):
    email_enabled: bool = False
    telegram_enabled: bool = False
    discord_enabled: bool = False
    min_score: float = 90.0
    notify_internships: bool = True
    notify_visa: bool = True
    notify_remote: bool = True


# ── Verification ──────────────────────────────────────────────────────────────

class VerificationLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    step: str
    status: str
    message: Optional[str] = None
    evidence: Optional[dict] = None
    created_at: datetime


class VerificationStatusOut(BaseModel):
    """Returned by POST /jobs/{id}/verify and GET /jobs/{id}/verification-logs."""
    job_id: uuid.UUID
    verification_status: VerificationStatus
    trust_score: Optional[float] = None
    trust_tier: Optional[str] = None
    official_job_url: Optional[str] = None
    last_verified_at: Optional[datetime] = None
    verification_notes: Optional[str] = None
    logs: list[VerificationLogOut] = Field(default_factory=list)


class LinkHealthCheckOut(BaseModel):
    """Returned by POST /jobs/health-check."""
    checked: int = 0
    healthy: int = 0
    expired: int = 0
    errors: int = 0
