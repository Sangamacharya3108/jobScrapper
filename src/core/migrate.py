"""SQLite schema migrations for new columns.

Each entry is (column_name, sql_typedef).  The helper is idempotent —
columns that already exist are silently skipped.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

# ── jobs table ───────────────────────────────────────────────────────────────
JOB_COLUMNS = [
    # Original columns
    ("is_fresher_friendly", "BOOLEAN DEFAULT 0"),
    ("experience_level", "VARCHAR(32)"),
    ("experience_required", "INTEGER"),
    ("experience_preferred", "INTEGER"),
    ("experience_confidence", "FLOAT"),
    ("country", "VARCHAR(128)"),
    ("state", "VARCHAR(128)"),
    ("city", "VARCHAR(128)"),
    ("is_onsite", "BOOLEAN DEFAULT 0"),
    ("work_mode", "VARCHAR(16)"),
    ("india_priority_score", "FLOAT"),
    ("relocation_support", "BOOLEAN"),
    ("international_accepted", "BOOLEAN"),
    ("official_application_url", "VARCHAR(2048)"),
    ("verified_link", "BOOLEAN DEFAULT 0"),
    ("selected_resume", "VARCHAR(128)"),
    ("application_deadline", "DATETIME"),
    # ── Verified Job Intelligence ──────────────────────────────────────────
    ("trust_score", "FLOAT"),
    ("official_job_url", "VARCHAR(2048)"),
    ("job_fingerprint", "VARCHAR(64)"),
    ("last_verified_at", "DATETIME"),
    ("verification_notes", "TEXT"),
]

# ── companies table ──────────────────────────────────────────────────────────
COMPANY_COLUMNS = [
    ("authenticity_score", "FLOAT DEFAULT 0"),
    # ── Company Intelligence ──────────────────────────────────────────────
    ("official_careers_url", "VARCHAR(1024)"),
    ("discovery_state", "VARCHAR(32)"),
    ("discovery_attempted_at", "DATETIME"),
]


async def migrate_sqlite(engine: AsyncEngine) -> None:
    """Run all pending ALTER TABLE migrations for SQLite.

    Safe to call on every startup — existing columns and indexes are skipped.
    """
    if not str(engine.url).startswith("sqlite"):
        return

    async with engine.begin() as conn:
        existing_jobs = await _columns(conn, "jobs")
        for col, typedef in JOB_COLUMNS:
            if col not in existing_jobs:
                await conn.execute(text(f"ALTER TABLE jobs ADD COLUMN {col} {typedef}"))

        existing_cos = await _columns(conn, "companies")
        for col, typedef in COMPANY_COLUMNS:
            if col not in existing_cos:
                await conn.execute(text(f"ALTER TABLE companies ADD COLUMN {col} {typedef}"))

        # saved_jobs table — create if missing
        await conn.execute(text(
            "CREATE TABLE IF NOT EXISTS saved_jobs ("
            "id VARCHAR(36) PRIMARY KEY, job_id VARCHAR(36) NOT NULL UNIQUE, "
            "saved_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
        ))

        # ── Production indexes (idempotent) ───────────────────────────────
        _indexes = [
            ("ix_jobs_status_trust",      "CREATE INDEX IF NOT EXISTS ix_jobs_status_trust ON jobs(status, trust_score)"),
            ("ix_jobs_status_verified_at","CREATE INDEX IF NOT EXISTS ix_jobs_status_verified_at ON jobs(status, verified_at)"),
            ("ix_jobs_dedup_hash",        "CREATE INDEX IF NOT EXISTS ix_jobs_dedup_hash ON jobs(dedup_hash)"),
            ("ix_jobs_last_verified_at",  "CREATE INDEX IF NOT EXISTS ix_jobs_last_verified_at ON jobs(last_verified_at)"),
            ("ix_jobs_discovered_at",     "CREATE INDEX IF NOT EXISTS ix_jobs_discovered_at ON jobs(discovered_at)"),
            ("ix_jobs_company_status",    "CREATE INDEX IF NOT EXISTS ix_jobs_company_status ON jobs(company_id, status)"),
            ("ix_companies_discovery",    "CREATE INDEX IF NOT EXISTS ix_companies_discovery_state ON companies(discovery_state)"),
            ("ix_vlog_job_step",          "CREATE INDEX IF NOT EXISTS ix_verification_logs_job_step ON verification_logs(job_id, step)"),
            ("ix_match_job_score",        "CREATE INDEX IF NOT EXISTS ix_match_scores_job_score ON match_scores(job_id, overall_score)"),
        ]
        for _name, _sql in _indexes:
            try:
                await conn.execute(text(_sql))
            except Exception:
                pass  # Already exists


async def _columns(conn, table: str) -> set[str]:
    result = await conn.execute(text(f"PRAGMA table_info({table})"))
    return {row[1] for row in result.fetchall()}
