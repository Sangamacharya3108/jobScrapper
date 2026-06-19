"""FastAPI route handlers."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.core.config import get_settings
from src.core.database import get_db
from src.models import (
    Application,
    ApplicationStatus,
    Company,
    CrawlLog,
    Job,
    JobStatus,
    MatchScore,
    Resume,
    SavedJob,
    VerificationLog,
    VerificationStatus,
)
from src.schemas import (
    ApplicationOut,
    CrawlLogOut,
    CrawlTriggerRequest,
    DashboardStats,
    FilterOptions,
    JobListResponse,
    JobOut,
    JobSearchRequest,
    LinkHealthCheckOut,
    MatchScoreOut,
    ResumeOut,
    VerificationLogOut,
    VerificationStatusOut,
)
from src.services.auto_apply import AutoApplicationEngine
from src.services.crawl_runner import get_crawl_status, schedule_crawl
from src.services.experience_classifier import LEVEL_LABELS, ExperienceLevel
from src.services.job_filters import apply_job_filters
from src.services.nl_search import NaturalLanguageSearch

router = APIRouter()
settings = get_settings()

# ── Dashboard ─────────────────────────────────────────────────────────────────

@router.get("/dashboard/stats", response_model=DashboardStats)
async def get_dashboard_stats(db: AsyncSession = Depends(get_db)):
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    verified = await db.scalar(
        select(func.count(Job.id)).where(Job.status == JobStatus.VERIFIED)
    )
    new_today = await db.scalar(
        select(func.count(Job.id)).where(Job.discovered_at >= today_start)
    )
    applied = await db.scalar(
        select(func.count(Application.id)).where(
            Application.status == ApplicationStatus.SUBMITTED
        )
    )
    pending = await db.scalar(
        select(func.count(Application.id)).where(
            Application.status == ApplicationStatus.PENDING
        )
    )
    rejected = await db.scalar(
        select(func.count(Job.id)).where(Job.status == JobStatus.REJECTED)
    )
    high_match = await db.scalar(
        select(func.count(Job.id)).where(
            Job.match_score >= settings.match_recommend_threshold
        )
    )
    internships = await db.scalar(
        select(func.count(Job.id)).where(
            Job.is_internship == True, Job.status == JobStatus.VERIFIED
        )
    )
    fresher = await db.scalar(
        select(func.count(Job.id)).where(
            Job.is_fresher_friendly == True, Job.status == JobStatus.VERIFIED
        )
    )
    remote = await db.scalar(
        select(func.count(Job.id)).where(
            Job.is_remote == True, Job.status == JobStatus.VERIFIED
        )
    )
    visa = await db.scalar(
        select(func.count(Job.id)).where(
            Job.visa_sponsorship == True, Job.status == JobStatus.VERIFIED
        )
    )
    # ── Intelligence stats ────────────────────────────────────────────────────
    highly_trusted = await db.scalar(
        select(func.count(Job.id)).where(
            Job.trust_score >= 95, Job.status == JobStatus.VERIFIED
        )
    )
    trusted = await db.scalar(
        select(func.count(Job.id)).where(
            Job.trust_score >= 80, Job.status == JobStatus.VERIFIED
        )
    )
    official_source = await db.scalar(
        select(func.count(Job.id)).where(
            Job.official_job_url.isnot(None), Job.status == JobStatus.VERIFIED
        )
    )
    avg_trust = await db.scalar(
        select(func.avg(Job.trust_score)).where(
            Job.trust_score.isnot(None), Job.status == JobStatus.VERIFIED
        )
    )
    top_companies_result = await db.execute(
        select(Company.name, func.count(Job.id).label("count"))
        .join(Job, Job.company_id == Company.id)
        .where(Job.status == JobStatus.VERIFIED)
        .group_by(Company.name)
        .order_by(func.count(Job.id).desc())
        .limit(10)
    )
    top_companies = [{"name": r[0], "count": r[1]} for r in top_companies_result.all()]

    return DashboardStats(
        verified_jobs=verified or 0,
        new_jobs_today=new_today or 0,
        applied_jobs=applied or 0,
        pending_applications=pending or 0,
        rejected_applications=rejected or 0,
        high_match_jobs=high_match or 0,
        internships=internships or 0,
        fresher_friendly_jobs=fresher or 0,
        remote_jobs=remote or 0,
        visa_sponsorship_jobs=visa or 0,
        top_companies=top_companies,
        highly_trusted_jobs=highly_trusted or 0,
        trusted_jobs=trusted or 0,
        official_source_jobs=official_source or 0,
        avg_trust_score=round(avg_trust, 1) if avg_trust else None,
    )


# ── Job listing ───────────────────────────────────────────────────────────────

@router.get("/jobs", response_model=JobListResponse)
async def list_jobs(
    status: JobStatus | None = None,
    min_score: float | None = Query(None, ge=0, le=100),
    remote_only: bool = False,
    internship_only: bool = False,
    fresher_friendly: bool = False,
    experience_levels: list[str] = Query(default=[]),
    country: str | None = None,
    state: str | None = None,
    city: str | None = None,
    remote: bool | None = None,
    hybrid: bool | None = None,
    onsite: bool | None = None,
    visa_sponsorship: bool | None = None,
    relocation_support: bool | None = None,
    international_accepted: bool | None = None,
    india_first: bool = False,
    min_authenticity: float = Query(0.0, ge=0, le=100),
    verified_link_only: bool = False,
    source: str | None = None,
    # ── Intelligence filters ──────────────────────────────────────────────────
    min_trust: float | None = Query(None, ge=0, le=100),
    official_only: bool = False,
    fresh_days: int | None = Query(None, ge=1, le=365),
    trust_tier: str | None = Query(None, pattern="^(highly_trusted|trusted|partial)$"),
    # ── Pagination ────────────────────────────────────────────────────────────
    limit: int = Query(50, le=200),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(Job)
        .join(Company, Job.company_id == Company.id)
        .options(selectinload(Job.company))
    )

    if status:
        query = query.where(Job.status == status)
    else:
        query = query.where(Job.status == JobStatus.VERIFIED)

    if min_score is not None:
        query = query.where(Job.match_score >= min_score)
    if remote_only or remote:
        query = query.where(Job.is_remote == True)
    if internship_only:
        query = query.where(Job.is_internship == True)
    if fresher_friendly:
        query = query.where(Job.is_fresher_friendly == True)
    if source:
        query = query.where(Job.source == source)

    query = apply_job_filters(
        query,
        experience_levels=experience_levels or None,
        fresher_friendly=fresher_friendly or None,
        country=country,
        state=state,
        city=city,
        remote=remote if not remote_only else True,
        hybrid=hybrid,
        onsite=onsite,
        visa_sponsorship=visa_sponsorship,
        relocation_support=relocation_support,
        international_accepted=international_accepted,
        min_authenticity=min_authenticity,
        verified_link_only=verified_link_only,
        india_first=india_first,
        min_trust=min_trust,
        official_only=official_only,
        fresh_days=fresh_days,
        trust_tier=trust_tier,
    )

    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query) or 0

    if india_first:
        query = query.order_by(
            Job.india_priority_score.desc().nullslast(),
            Job.match_score.desc().nullslast(),
            Job.discovered_at.desc(),
        )
    else:
        query = query.order_by(
            Job.trust_score.desc().nullslast(),
            Job.match_score.desc().nullslast(),
            Job.discovered_at.desc(),
        )
    query = query.offset(offset).limit(limit)

    result = await db.execute(query)
    jobs = result.scalars().unique().all()

    return JobListResponse(total=total, items=[JobOut.model_validate(j) for j in jobs])


# ── Search ────────────────────────────────────────────────────────────────────

@router.post("/jobs/search", response_model=JobListResponse)
async def search_jobs(body: JobSearchRequest, db: AsyncSession = Depends(get_db)):
    nl = NaturalLanguageSearch()
    parsed = nl.parse(body.q, india_first=body.india_first)

    query = (
        select(Job)
        .join(Company, Job.company_id == Company.id)
        .options(selectinload(Job.company))
    )
    query = query.where(Job.status == JobStatus.VERIFIED)

    if body.min_score is not None:
        query = query.where(Job.match_score >= body.min_score)

    query = apply_job_filters(
        query,
        experience_levels=body.experience_levels or parsed.experience_levels,
        fresher_friendly=(
            body.fresher_friendly
            if body.fresher_friendly is not None
            else parsed.fresher_friendly
        ),
        country=body.country or parsed.country,
        city=body.city or parsed.city,
        remote=body.remote if body.remote is not None else parsed.remote,
        hybrid=body.hybrid,
        onsite=body.onsite,
        visa_sponsorship=(
            body.visa_sponsorship
            if body.visa_sponsorship is not None
            else parsed.visa_sponsorship
        ),
        relocation_support=body.relocation_support,
        international_accepted=body.international_accepted,
        india_first=body.india_first,
        role_keywords=parsed.role_keywords,
        min_authenticity=80.0 if body.strict else 0.0,
        verified_link_only=body.strict,
        # Intelligence filters from request body
        min_trust=body.min_trust,
        official_only=body.official_only,
        fresh_days=body.fresh_days,
    )

    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    query = query.order_by(
        Job.trust_score.desc().nullslast(),
        Job.match_score.desc().nullslast(),
    ).offset(body.offset).limit(body.limit)

    jobs = (await db.execute(query)).scalars().unique().all()
    return JobListResponse(total=total, items=[JobOut.model_validate(j) for j in jobs])


# ── Filter options ────────────────────────────────────────────────────────────

@router.get("/jobs/filters/options", response_model=FilterOptions)
async def filter_options(db: AsyncSession = Depends(get_db)):
    countries = (
        await db.execute(
            select(Job.country)
            .where(Job.country.isnot(None), Job.status == JobStatus.VERIFIED)
            .distinct()
        )
    ).scalars().all()

    states = (
        await db.execute(
            select(Job.state)
            .where(Job.state.isnot(None), Job.status == JobStatus.VERIFIED)
            .distinct()
            .limit(50)
        )
    ).scalars().all()

    cities = (
        await db.execute(
            select(Job.city)
            .where(Job.city.isnot(None), Job.status == JobStatus.VERIFIED)
            .distinct()
            .limit(50)
        )
    ).scalars().all()

    sources = (
        await db.execute(
            select(Job.source)
            .where(Job.status == JobStatus.VERIFIED)
            .distinct()
        )
    ).scalars().all()

    levels = [
        {"value": lv.value, "label": LEVEL_LABELS[lv]}
        for lv in ExperienceLevel
        if lv != ExperienceLevel.UNKNOWN
    ]

    from src.services.location_normalizer import WORLDWIDE_COUNTRIES
    all_countries = sorted(set(WORLDWIDE_COUNTRIES) | {c for c in countries if c})

    trust_tiers = [
        {"value": "highly_trusted", "label": "Highly Trusted (95+)"},
        {"value": "trusted",        "label": "Trusted (80+)"},
        {"value": "partial",        "label": "Partially Verified (60+)"},
    ]

    return FilterOptions(
        experience_levels=levels,
        countries=all_countries,
        states=sorted([s for s in states if s]),
        cities=sorted([c for c in cities if c]),
        work_modes=["remote", "hybrid", "onsite"],
        trust_tiers=trust_tiers,
        sources=sorted([s for s in sources if s]),
    )


# ── Job detail ────────────────────────────────────────────────────────────────

@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Job).options(selectinload(Job.company)).where(Job.id == job_id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(404, "Job not found")
    return JobOut.model_validate(job)


@router.get("/jobs/{job_id}/matches", response_model=list[MatchScoreOut])
async def get_job_matches(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(MatchScore)
        .where(MatchScore.job_id == job_id)
        .order_by(MatchScore.overall_score.desc())
    )
    return [MatchScoreOut.model_validate(m) for m in result.scalars().all()]


# ── Verification endpoints ────────────────────────────────────────────────────

@router.get("/jobs/{job_id}/verification-logs", response_model=VerificationStatusOut)
async def get_verification_status(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Return full verification status + step logs for a job."""
    result = await db.execute(
        select(Job).options(selectinload(Job.company)).where(Job.id == job_id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(404, "Job not found")

    logs_result = await db.execute(
        select(VerificationLog)
        .where(VerificationLog.job_id == job_id)
        .order_by(VerificationLog.created_at.asc())
    )
    logs = [VerificationLogOut.model_validate(l) for l in logs_result.scalars().all()]

    trust_tier = None
    if job.trust_score is not None:
        if job.trust_score >= 95:
            trust_tier = "highly_trusted"
        elif job.trust_score >= 80:
            trust_tier = "trusted"
        elif job.trust_score >= 60:
            trust_tier = "partial"
        else:
            trust_tier = "unverified"

    return VerificationStatusOut(
        job_id=job.id,
        verification_status=job.verification_status,
        trust_score=job.trust_score,
        trust_tier=trust_tier,
        official_job_url=job.official_job_url,
        last_verified_at=job.last_verified_at,
        verification_notes=job.verification_notes,
        logs=logs,
    )


@router.post("/jobs/{job_id}/verify", response_model=VerificationStatusOut)
async def reverify_job(
    job_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Trigger re-verification of a single job (runs immediately in-request)."""
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.company))
        .where(Job.id == job_id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(404, "Job not found")

    from src.services.verification import VerificationEngine
    engine = VerificationEngine()
    await engine.reverify_job(db, job)
    await db.commit()

    # Reload logs
    logs_result = await db.execute(
        select(VerificationLog)
        .where(VerificationLog.job_id == job_id)
        .order_by(VerificationLog.created_at.asc())
    )
    logs = [VerificationLogOut.model_validate(l) for l in logs_result.scalars().all()]

    trust_tier = None
    if job.trust_score is not None:
        if job.trust_score >= 95:
            trust_tier = "highly_trusted"
        elif job.trust_score >= 80:
            trust_tier = "trusted"
        elif job.trust_score >= 60:
            trust_tier = "partial"
        else:
            trust_tier = "unverified"

    return VerificationStatusOut(
        job_id=job.id,
        verification_status=job.verification_status,
        trust_score=job.trust_score,
        trust_tier=trust_tier,
        official_job_url=job.official_job_url,
        last_verified_at=job.last_verified_at,
        verification_notes=job.verification_notes,
        logs=logs,
    )


@router.post("/jobs/verify-pending")
async def verify_pending_jobs(background_tasks: BackgroundTasks):
    """Enqueue background re-verification of all PENDING_VERIFICATION jobs."""
    from src.services.crawl_runner import verify_pending_jobs as _vpj
    background_tasks.add_task(_vpj)
    return {"message": "Verification queued for pending jobs"}


@router.post("/jobs/health-check", response_model=LinkHealthCheckOut)
async def run_link_health_check(background_tasks: BackgroundTasks):
    """Enqueue a background link-health pass over all VERIFIED jobs."""
    from src.services.link_health_monitor import LinkHealthMonitor
    monitor = LinkHealthMonitor()
    background_tasks.add_task(monitor.run_batch)
    return LinkHealthCheckOut(checked=0, healthy=0, expired=0, errors=0)


# ── Applications ──────────────────────────────────────────────────────────────

@router.post("/jobs/{job_id}/apply", response_model=ApplicationOut)
async def apply_to_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    # Load company relationship so trust scoring works inside auto_apply
    result = await db.execute(
        select(Job)
        .options(selectinload(Job.company))
        .where(Job.id == job_id)
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(404, "Job not found")

    engine = AutoApplicationEngine()
    app = await engine.apply_to_job(db, job)
    await db.commit()
    return ApplicationOut.model_validate(app)


@router.get("/applications", response_model=list[ApplicationOut])
async def list_applications(
    status: ApplicationStatus | None = None,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    query = select(Application).options(
        selectinload(Application.job).selectinload(Job.company)
    )
    if status:
        query = query.where(Application.status == status)
    query = query.order_by(Application.created_at.desc()).limit(limit)

    result = await db.execute(query)
    return [ApplicationOut.model_validate(a) for a in result.scalars().all()]


# ── Resumes ───────────────────────────────────────────────────────────────────

@router.get("/resumes", response_model=list[ResumeOut])
async def list_resumes(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Resume).where(Resume.is_active == True))
    return [ResumeOut.model_validate(r) for r in result.scalars().all()]


@router.post("/resumes/sync")
async def sync_resumes_endpoint(db: AsyncSession = Depends(get_db)):
    from src.core.database import AsyncSessionLocal
    from src.services.resume_service import ResumeService
    service = ResumeService()
    async with AsyncSessionLocal() as session:
        synced = await service.sync_resumes(session)
        rescore = {}
        if synced:
            rescore = await service.rescore_all_jobs(session)
        await session.commit()
    return {"synced": len(synced), "names": [r.name for r in synced], "rescore": rescore}


# ── Crawl ─────────────────────────────────────────────────────────────────────

@router.post("/crawl/trigger")
async def trigger_crawl(request: CrawlTriggerRequest, background_tasks: BackgroundTasks):
    status = get_crawl_status()
    if status["running"] and not request.force:
        return {"message": "Crawl already running", "status": status}

    sources = request.sources
    if settings.use_celery:
        try:
            from src.workers.tasks import crawl_all_sources, crawl_source

            if sources and len(sources) == 1:
                crawl_source.delay(sources[0])
            else:
                crawl_all_sources.delay(sources)
            return {"message": "Crawl queued via Celery", "sources": sources}
        except Exception as e:
            pass  # Fall through to background task

    background_tasks.add_task(schedule_crawl, sources)
    return {"message": "Crawl started in background", "sources": sources}


@router.get("/crawl/status")
async def crawl_status():
    return get_crawl_status()


@router.get("/crawl/logs", response_model=list[CrawlLogOut])
async def crawl_logs(limit: int = 20, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(CrawlLog).order_by(CrawlLog.started_at.desc()).limit(limit)
    )
    return [CrawlLogOut.model_validate(l) for l in result.scalars().all()]


# ── Enrichment ────────────────────────────────────────────────────────────────

@router.post("/jobs/enrich-all")
async def enrich_all_jobs(background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    """Enrich all VERIFIED jobs: experience, location, visa, authenticity, trust score."""
    from src.services.job_enrichment import JobEnrichmentService
    from src.core.database import AsyncSessionLocal

    async def _run():
        from sqlalchemy import select
        from src.models import Job, JobStatus
        service = JobEnrichmentService()
        count = 0
        async with AsyncSessionLocal() as session:
            result = await session.execute(
                select(Job)
                .options(selectinload(Job.company))
                .where(Job.status == JobStatus.VERIFIED)
                .limit(500)
            )
            jobs = result.scalars().all()
            for job in jobs:
                if job.company:
                    await service.enrich_job(session, job, job.company)
                    count += 1
            await session.commit()

    background_tasks.add_task(_run)
    return {"message": "Enrichment queued", "note": "Running in background"}


# ── Saved jobs ────────────────────────────────────────────────────────────────

@router.post("/jobs/{job_id}/save")
async def save_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Job).where(Job.id == job_id))
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Job not found")

    existing = await db.execute(select(SavedJob).where(SavedJob.job_id == job_id))
    if existing.scalar_one_or_none():
        return {"message": "Already saved"}

    db.add(SavedJob(job_id=job_id))
    await db.commit()
    return {"message": "Job saved"}


# ── Application Review Queue ──────────────────────────────────────────────────

@router.get("/review-queue", summary="List pending applications awaiting review")
async def list_review_queue(
    limit: int = Query(50, le=200),
    db: AsyncSession = Depends(get_db),
):
    from src.services.application_queue import ApplicationReviewQueue
    q = ApplicationReviewQueue()
    items = await q.get_pending(db, limit=limit)
    return [
        {
            "id": str(item.id),
            "job_id": str(item.job_id),
            "resume_id": str(item.resume_id) if item.resume_id else None,
            "status": item.status,
            "match_score": item.match_score,
            "trust_score": item.trust_score,
            "queued_at": item.queued_at.isoformat(),
        }
        for item in items
    ]


@router.post("/review-queue/{review_id}/approve")
async def approve_application(
    review_id: uuid.UUID,
    reviewed_by: str = "user",
    db: AsyncSession = Depends(get_db),
):
    from src.services.application_queue import ApplicationReviewQueue
    q = ApplicationReviewQueue()
    app = await q.approve(db, review_id, reviewed_by=reviewed_by)
    if not app:
        raise HTTPException(404, "Review item not found or not pending")
    await db.commit()
    return {"message": "Application approved and submitted", "status": app.status}


@router.post("/review-queue/{review_id}/reject")
async def reject_application(
    review_id: uuid.UUID,
    reason: str = "",
    reviewed_by: str = "user",
    db: AsyncSession = Depends(get_db),
):
    from src.services.application_queue import ApplicationReviewQueue
    q = ApplicationReviewQueue()
    ok = await q.reject(db, review_id, reason=reason, reviewed_by=reviewed_by)
    if not ok:
        raise HTTPException(404, "Review item not found or not pending")
    await db.commit()
    return {"message": "Application rejected"}


@router.get("/jobs/{job_id}/audit-log", summary="Full audit trail for a job's applications")
async def get_job_audit_log(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Job).where(Job.id == job_id))
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Job not found")

    from src.services.application_queue import ApplicationReviewQueue
    q = ApplicationReviewQueue()
    events = await q.get_audit_log(db, job_id)
    return [
        {
            "id": str(e.id),
            "event": e.event,
            "actor": e.actor,
            "detail": e.detail,
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]


@router.get("/scrapers/health", summary="Circuit breaker and scraper health stats")
async def scraper_health():
    from src.scrapers.resilience import get_all_breaker_stats, get_all_scraper_stats
    return {
        "circuit_breakers": get_all_breaker_stats(),
        "scraper_stats": get_all_scraper_stats(),
    }
