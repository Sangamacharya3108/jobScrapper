"""SQLAlchemy ORM models."""

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database import Base


class JobStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    PENDING_VERIFICATION = "pending_verification"
    VERIFIED = "verified"
    REJECTED = "rejected"
    EXPIRED = "expired"
    APPLIED = "applied"


class VerificationStatus(str, enum.Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    FAILED = "failed"
    SUSPICIOUS = "suspicious"


class ApplicationStatus(str, enum.Enum):
    PENDING = "pending"
    SUBMITTED = "submitted"
    FAILED = "failed"
    DUPLICATE = "duplicate"
    SKIPPED = "skipped"
    DRY_RUN = "dry_run"


class CrawlStatus(str, enum.Enum):
    STARTED = "started"
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    normalized_name: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    website: Mapped[Optional[str]] = mapped_column(String(1024))
    careers_url: Mapped[Optional[str]] = mapped_column(String(1024))
    ats_type: Mapped[Optional[str]] = mapped_column(String(64))
    ats_slug: Mapped[Optional[str]] = mapped_column(String(256))
    logo_url: Mapped[Optional[str]] = mapped_column(String(1024))
    industry: Mapped[Optional[str]] = mapped_column(String(256))
    size: Mapped[Optional[str]] = mapped_column(String(64))
    headquarters: Mapped[Optional[str]] = mapped_column(String(256))
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    authenticity_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)
    # ── Company Intelligence fields ─────────────────────────────────────────
    official_careers_url: Mapped[Optional[str]] = mapped_column(String(1024))
    discovery_state: Mapped[Optional[str]] = mapped_column(String(32))   # pending|found|failed
    discovery_attempted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # ────────────────────────────────────────────────────────────────────────
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    jobs: Mapped[list["Job"]] = relationship(back_populates="company", lazy="noload")

    __table_args__ = (
        UniqueConstraint("normalized_name", name="uq_companies_normalized_name"),
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("companies.id"), nullable=False, index=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(256))
    requisition_id: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    normalized_title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    location: Mapped[Optional[str]] = mapped_column(String(512))
    normalized_location: Mapped[Optional[str]] = mapped_column(String(512), index=True)
    is_remote: Mapped[bool] = mapped_column(Boolean, default=False)
    is_hybrid: Mapped[bool] = mapped_column(Boolean, default=False)
    is_internship: Mapped[bool] = mapped_column(Boolean, default=False)
    is_fresher_friendly: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    experience_level: Mapped[Optional[str]] = mapped_column(String(32), index=True)
    experience_required: Mapped[Optional[int]] = mapped_column(Integer)
    experience_preferred: Mapped[Optional[int]] = mapped_column(Integer)
    experience_confidence: Mapped[Optional[float]] = mapped_column(Float)
    country: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    state: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    city: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    is_onsite: Mapped[bool] = mapped_column(Boolean, default=False)
    work_mode: Mapped[Optional[str]] = mapped_column(String(16), index=True)
    india_priority_score: Mapped[Optional[float]] = mapped_column(Float, index=True)
    relocation_support: Mapped[Optional[bool]] = mapped_column(Boolean)
    international_accepted: Mapped[Optional[bool]] = mapped_column(Boolean)
    official_application_url: Mapped[Optional[str]] = mapped_column(String(2048))
    verified_link: Mapped[bool] = mapped_column(Boolean, default=False)
    selected_resume: Mapped[Optional[str]] = mapped_column(String(128))
    application_deadline: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    visa_sponsorship: Mapped[Optional[bool]] = mapped_column(Boolean)
    experience_min: Mapped[Optional[int]] = mapped_column(Integer)
    experience_max: Mapped[Optional[int]] = mapped_column(Integer)
    salary_min: Mapped[Optional[float]] = mapped_column(Float)
    salary_max: Mapped[Optional[float]] = mapped_column(Float)
    salary_currency: Mapped[Optional[str]] = mapped_column(String(8))
    employment_type: Mapped[Optional[str]] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    application_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    official_url: Mapped[Optional[str]] = mapped_column(String(2048))
    ats_url: Mapped[Optional[str]] = mapped_column(String(2048))
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    status: Mapped[JobStatus] = mapped_column(Enum(JobStatus, native_enum=False), default=JobStatus.DISCOVERED, index=True)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        Enum(VerificationStatus, native_enum=False), default=VerificationStatus.PENDING, index=True
    )
    is_official: Mapped[bool] = mapped_column(Boolean, default=False)
    dedup_hash: Mapped[Optional[str]] = mapped_column(String(64))
    required_skills: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    preferred_skills: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    education_requirements: Mapped[Optional[str]] = mapped_column(Text)
    keywords: Mapped[Optional[list]] = mapped_column(JSON, default=list)
    match_score: Mapped[Optional[float]] = mapped_column(Float, index=True)
    # ── Verified Job Intelligence fields ────────────────────────────────────
    trust_score: Mapped[Optional[float]] = mapped_column(Float, index=True)
    official_job_url: Mapped[Optional[str]] = mapped_column(String(2048))
    job_fingerprint: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    verification_notes: Mapped[Optional[str]] = mapped_column(Text)
    # ────────────────────────────────────────────────────────────────────────
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    company: Mapped["Company"] = relationship(back_populates="jobs", lazy="noload")
    match_scores: Mapped[list["MatchScore"]] = relationship(back_populates="job", lazy="noload")
    applications: Mapped[list["Application"]] = relationship(back_populates="job", lazy="noload")
    verification_logs: Mapped[list["VerificationLog"]] = relationship(back_populates="job", lazy="noload")

    __table_args__ = (
        Index("ix_jobs_source_external", "source", "external_id"),
        Index("ix_jobs_status_match", "status", "match_score"),
        # ── Production indexes ─────────────────────────────────────────────
        Index("ix_jobs_dedup_hash", "dedup_hash"),
        Index("ix_jobs_status_trust", "status", "trust_score"),
        Index("ix_jobs_status_verified_at", "status", "verified_at"),
        Index("ix_jobs_last_verified_at", "last_verified_at"),
        Index("ix_jobs_discovered_at", "discovered_at"),
        Index("ix_jobs_company_status", "company_id", "status"),
    )


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(256), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    target_roles: Mapped[list] = mapped_column(JSON, default=list)
    skills: Mapped[list] = mapped_column(JSON, default=list)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    raw_text: Mapped[Optional[str]] = mapped_column(Text)
    embedding_id: Mapped[Optional[str]] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    match_scores: Mapped[list["MatchScore"]] = relationship(back_populates="resume", lazy="noload")
    applications: Mapped[list["Application"]] = relationship(back_populates="resume", lazy="noload")


class MatchScore(Base):
    __tablename__ = "match_scores"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    resume_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("resumes.id"), nullable=False, index=True)
    overall_score: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    ats_score: Mapped[float] = mapped_column(Float, default=0.0)
    semantic_score: Mapped[float] = mapped_column(Float, default=0.0)
    skill_overlap_score: Mapped[float] = mapped_column(Float, default=0.0)
    title_relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    location_score: Mapped[float] = mapped_column(Float, default=0.0)
    experience_score: Mapped[float] = mapped_column(Float, default=0.0)
    matched_skills: Mapped[list] = mapped_column(JSON, default=list)
    missing_skills: Mapped[list] = mapped_column(JSON, default=list)
    is_recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    is_auto_apply: Mapped[bool] = mapped_column(Boolean, default=False)
    reasoning: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped["Job"] = relationship(back_populates="match_scores")
    resume: Mapped["Resume"] = relationship(back_populates="match_scores")

    __table_args__ = (
        UniqueConstraint("job_id", "resume_id", name="uq_match_job_resume"),
    )


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    resume_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("resumes.id"), nullable=True, index=True)
    external_application_id: Mapped[Optional[str]] = mapped_column(String(256))
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, native_enum=False), default=ApplicationStatus.PENDING, index=True
    )
    cover_letter: Mapped[Optional[str]] = mapped_column(Text)
    form_responses: Mapped[Optional[dict]] = mapped_column(JSON, default=dict)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    screenshot_path: Mapped[Optional[str]] = mapped_column(String(1024))
    is_dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    job: Mapped["Job"] = relationship(back_populates="applications")
    resume: Mapped["Resume"] = relationship(back_populates="applications")
    history: Mapped[list["ApplicationHistory"]] = relationship(back_populates="application", lazy="noload")

    __table_args__ = (
        UniqueConstraint("job_id", name="uq_application_job"),
    )


class ApplicationHistory(Base):
    __tablename__ = "application_history"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    details: Mapped[Optional[dict]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    application: Mapped["Application"] = relationship(back_populates="history")


class VerificationLog(Base):
    __tablename__ = "verification_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, index=True)
    step: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[Optional[str]] = mapped_column(Text)
    evidence: Mapped[Optional[dict]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    job: Mapped["Job"] = relationship(back_populates="verification_logs")


class CrawlLog(Base):
    __tablename__ = "crawl_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[CrawlStatus] = mapped_column(Enum(CrawlStatus, native_enum=False), default=CrawlStatus.STARTED)
    jobs_found: Mapped[int] = mapped_column(Integer, default=0)
    jobs_new: Mapped[int] = mapped_column(Integer, default=0)
    jobs_updated: Mapped[int] = mapped_column(Integer, default=0)
    jobs_rejected: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float)
    metadata_: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class UserPreferences(Base):
    __tablename__ = "user_preferences"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SavedJob(Base):
    __tablename__ = "saved_jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), nullable=False, unique=True, index=True)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    normalized_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    category: Mapped[Optional[str]] = mapped_column(String(64))
    aliases: Mapped[list] = mapped_column(JSON, default=list)
