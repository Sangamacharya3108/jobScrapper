"""Manual Review Queue and Application Audit Log.

When auto_apply fires, jobs that meet scoring thresholds but haven't been
manually reviewed are queued here instead of applied immediately.

Provides:
  - ApplicationReviewQueue.enqueue()   — put a job in review
  - ApplicationReviewQueue.approve()   — human approves → triggers apply
  - ApplicationReviewQueue.reject()    — human rejects → skips
  - ApplicationAuditLog.record()       — immutable event log for every action
"""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import Enum as SAEnum, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy import DateTime, Float, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import func

from src.core.database import Base
from src.core.logging import get_logger
from src.models import Application, ApplicationStatus, Job, Resume

logger = get_logger(__name__)


# ── Review Queue Status ───────────────────────────────────────────────────────

class ReviewStatus(str, Enum):
    PENDING   = "pending"    # Waiting for human review
    APPROVED  = "approved"   # Approved — application will be submitted
    REJECTED  = "rejected"   # Human rejected this application
    EXPIRED   = "expired"    # Job expired before review
    APPLIED   = "applied"    # Application submitted after approval


# ── ORM Models ────────────────────────────────────────────────────────────────

class ApplicationReviewItem(Base):
    """One queued application awaiting human review."""
    __tablename__ = "application_review_queue"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id"), nullable=False, index=True
    )
    resume_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("resumes.id"), nullable=True
    )
    status: Mapped[ReviewStatus] = mapped_column(
        SAEnum(ReviewStatus, native_enum=False),
        default=ReviewStatus.PENDING,
        index=True,
    )
    match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    trust_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cover_letter: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reject_reason: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    __table_args__ = (
        UniqueConstraint("job_id", name="uq_review_queue_job"),
        Index("ix_review_queue_status", "status"),
    )


class ApplicationAuditEvent(Base):
    """Immutable audit trail — every action on every application."""
    __tablename__ = "application_audit_log"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id"), nullable=False, index=True
    )
    application_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("applications.id"), nullable=True, index=True
    )
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(128), default="system", nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )

    __table_args__ = (
        Index("ix_audit_log_job_event", "job_id", "event"),
    )


# ── Service ───────────────────────────────────────────────────────────────────

class ApplicationReviewQueue:
    """Manage the manual review queue for auto-apply candidates."""

    async def enqueue(
        self,
        session: AsyncSession,
        job: Job,
        resume: Resume | None,
        cover_letter: str,
        match_score: float,
        trust_score: float | None,
    ) -> ApplicationReviewItem:
        """Add a job to the review queue.  Idempotent — ignores duplicates."""
        # Check if already queued
        existing = await session.execute(
            select(ApplicationReviewItem).where(
                ApplicationReviewItem.job_id == job.id,
                ApplicationReviewItem.status == ReviewStatus.PENDING,
            )
        )
        if existing.scalar_one_or_none():
            logger.info("review_already_queued", job_id=str(job.id))
            return existing.scalar_one()

        item = ApplicationReviewItem(
            job_id=job.id,
            resume_id=resume.id if resume else None,
            match_score=match_score,
            trust_score=trust_score,
            cover_letter=cover_letter,
        )
        session.add(item)

        await self._audit(session, job.id, None, "queued_for_review", detail=(
            f"match={match_score:.1f} trust={trust_score}"
        ))

        logger.info(
            "application_queued_for_review",
            job_id=str(job.id),
            title=job.title,
            match_score=match_score,
            trust_score=trust_score,
        )
        return item

    async def approve(
        self,
        session: AsyncSession,
        review_id: uuid.UUID,
        reviewed_by: str = "user",
    ) -> Application | None:
        """Approve a queued item → trigger the actual application."""
        result = await session.execute(
            select(ApplicationReviewItem).where(ApplicationReviewItem.id == review_id)
        )
        item = result.scalar_one_or_none()
        if not item:
            return None
        if item.status != ReviewStatus.PENDING:
            logger.warning("review_not_pending", review_id=str(review_id), status=item.status)
            return None

        # Load job
        job_result = await session.execute(
            select(Job).where(Job.id == item.job_id)
        )
        job = job_result.scalar_one_or_none()
        if not job:
            return None

        # Update review record
        item.status = ReviewStatus.APPROVED
        item.reviewed_at = datetime.now(timezone.utc)
        item.reviewed_by = reviewed_by

        # Fire application
        from src.services.auto_apply import AutoApplicationEngine
        engine = AutoApplicationEngine()
        resume_obj = None
        if item.resume_id:
            r = await session.execute(select(Resume).where(Resume.id == item.resume_id))
            resume_obj = r.scalar_one_or_none()

        app = await engine.apply_to_job(session, job, resume=resume_obj)
        item.status = ReviewStatus.APPLIED

        await self._audit(
            session, job.id, app.id, "approved",
            actor=reviewed_by,
            detail=f"application_status={app.status.value}",
        )
        logger.info(
            "application_approved_and_submitted",
            job_id=str(job.id),
            app_status=app.status.value,
            reviewed_by=reviewed_by,
        )
        return app

    async def reject(
        self,
        session: AsyncSession,
        review_id: uuid.UUID,
        reason: str = "",
        reviewed_by: str = "user",
    ) -> bool:
        """Reject a queued application."""
        result = await session.execute(
            select(ApplicationReviewItem).where(ApplicationReviewItem.id == review_id)
        )
        item = result.scalar_one_or_none()
        if not item or item.status != ReviewStatus.PENDING:
            return False

        item.status = ReviewStatus.REJECTED
        item.reviewed_at = datetime.now(timezone.utc)
        item.reviewed_by = reviewed_by
        item.reject_reason = reason[:512] if reason else None

        await self._audit(
            session, item.job_id, None, "rejected",
            actor=reviewed_by,
            detail=reason,
        )
        logger.info(
            "application_rejected",
            job_id=str(item.job_id),
            reason=reason,
            reviewed_by=reviewed_by,
        )
        return True

    async def get_pending(
        self, session: AsyncSession, limit: int = 50
    ) -> list[ApplicationReviewItem]:
        result = await session.execute(
            select(ApplicationReviewItem)
            .where(ApplicationReviewItem.status == ReviewStatus.PENDING)
            .order_by(ApplicationReviewItem.queued_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def expire_stale(self, session: AsyncSession) -> int:
        """Mark pending items as expired when their job is no longer VERIFIED."""
        from src.models import JobStatus

        result = await session.execute(
            select(ApplicationReviewItem.id)
            .join(Job, ApplicationReviewItem.job_id == Job.id)
            .where(
                ApplicationReviewItem.status == ReviewStatus.PENDING,
                Job.status.in_([JobStatus.EXPIRED, JobStatus.REJECTED]),
            )
        )
        ids = [row[0] for row in result.all()]
        if ids:
            await session.execute(
                update(ApplicationReviewItem)
                .where(ApplicationReviewItem.id.in_(ids))
                .values(status=ReviewStatus.EXPIRED)
            )
        return len(ids)

    # ── Audit helpers ─────────────────────────────────────────────────────────

    async def _audit(
        self,
        session: AsyncSession,
        job_id: uuid.UUID,
        application_id: uuid.UUID | None,
        event: str,
        actor: str = "system",
        detail: str = "",
    ) -> None:
        session.add(ApplicationAuditEvent(
            job_id=job_id,
            application_id=application_id,
            event=event,
            actor=actor,
            detail=detail[:2000] if detail else None,
        ))

    async def get_audit_log(
        self,
        session: AsyncSession,
        job_id: uuid.UUID,
    ) -> list[ApplicationAuditEvent]:
        result = await session.execute(
            select(ApplicationAuditEvent)
            .where(ApplicationAuditEvent.job_id == job_id)
            .order_by(ApplicationAuditEvent.created_at.asc())
        )
        return list(result.scalars().all())
