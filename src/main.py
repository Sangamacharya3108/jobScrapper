"""FastAPI application entry point."""

import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.api.routes import router as api_router
from src.core.config import get_settings
from src.core.database import engine, Base
from src.core.health import health_router
from src.core.migrate import migrate_sqlite
from src.core.logging import setup_logging, get_logger
from src.core.redis_client import close_redis
from src.scrapers.browser import close_browser_pool

from src.core.middleware import (
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
    RateLimitMiddleware,
)

ROOT = Path(__file__).resolve().parent.parent
settings = get_settings()
logger = get_logger(__name__)

templates = Jinja2Templates(directory=str(ROOT / "src" / "dashboard" / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(settings.debug)
    Path(ROOT / "data" / "resumes").mkdir(parents=True, exist_ok=True)
    Path(ROOT / "data" / "faiss").mkdir(parents=True, exist_ok=True)
    Path(ROOT / "data" / "screenshots").mkdir(parents=True, exist_ok=True)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await migrate_sqlite(engine)

    # Ensure review queue tables exist (imported so SQLAlchemy knows about them)
    from src.services.application_queue import (  # noqa: F401
        ApplicationReviewItem, ApplicationAuditEvent
    )

    # Auto-sync resumes in the background so startup never blocks on model download
    async def _bg_resume_sync():
        try:
            import asyncio as _aio
            from src.core.database import AsyncSessionLocal
            from src.services.resume_service import ResumeService
            await _aio.sleep(2)   # let server finish binding first
            service = ResumeService()
            async with AsyncSessionLocal() as session:
                synced = await service.sync_resumes(session)
                if synced:
                    await service.rescore_all_jobs(session)
                    logger.info("resumes_auto_synced", count=len(synced))
                await session.commit()
        except Exception as e:
            logger.warning("resume_auto_sync_skipped", error=str(e))

    import asyncio as _asyncio
    _asyncio.create_task(_bg_resume_sync())

    logger.info("application_started", env=settings.app_env)
    yield

    await close_browser_pool()
    await close_redis()
    await engine.dispose()
    logger.info("application_stopped")


app = FastAPI(
    title=settings.app_name,
    description="AI Job Discovery and Auto-Application Platform",
    version="1.0.0",
    lifespan=lifespan,
    # Hide docs in production
    docs_url="/docs" if settings.app_env != "production" else None,
    redoc_url="/redoc" if settings.app_env != "production" else None,
)

# ── Middleware (order matters: outermost runs first on request, last on response)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://localhost:3000"]
    if settings.app_env != "production"
    else [],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

static_path = ROOT / "src" / "dashboard" / "static"
if static_path.exists():
    app.mount("/static", StaticFiles(directory=str(static_path)), name="static")

app.include_router(api_router, prefix="/api/v1")
app.include_router(health_router)  # /health, /ready, /metrics at root


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request})


@app.get("/health")
async def health():
    return {"status": "healthy", "app": settings.app_name}
