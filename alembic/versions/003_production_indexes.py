"""Production indexes and constraints.

Revision ID: 003_production_indexes
Revises: 002_verified_job_intelligence
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003_production_indexes"
down_revision: Union[str, None] = "002_verified_job_intelligence"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _index_exists(connection, index_name: str) -> bool:
    """Check if an index already exists (idempotent helper)."""
    result = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM pg_indexes WHERE indexname = :name"
        ),
        {"name": index_name},
    )
    return result.scalar() > 0


def upgrade() -> None:
    # Use batch_alter_table for SQLite compatibility
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.create_index("ix_jobs_status_trust", ["status", "trust_score"])
        batch_op.create_index("ix_jobs_status_verified_at", ["status", "verified_at"])
        batch_op.create_index("ix_jobs_last_verified_at", ["last_verified_at"])
        batch_op.create_index("ix_jobs_discovered_at", ["discovered_at"])
        batch_op.create_index("ix_jobs_company_status", ["company_id", "status"])

    # Ensure dedup_hash index exists (may have been created inline)
    with op.batch_alter_table("jobs") as batch_op:
        try:
            batch_op.create_index("ix_jobs_dedup_hash", ["dedup_hash"])
        except Exception:
            pass  # Already exists

    # companies — index on discovery_state for batch queries
    with op.batch_alter_table("companies") as batch_op:
        batch_op.create_index("ix_companies_discovery_state", ["discovery_state"])

    # verification_logs — index on (job_id, step) for fast log retrieval
    with op.batch_alter_table("verification_logs") as batch_op:
        batch_op.create_index("ix_verification_logs_job_step", ["job_id", "step"])

    # match_scores — index on job_id + overall_score for sorting
    with op.batch_alter_table("match_scores") as batch_op:
        batch_op.create_index("ix_match_scores_job_score", ["job_id", "overall_score"])


def downgrade() -> None:
    with op.batch_alter_table("match_scores") as batch_op:
        batch_op.drop_index("ix_match_scores_job_score")

    with op.batch_alter_table("verification_logs") as batch_op:
        batch_op.drop_index("ix_verification_logs_job_step")

    with op.batch_alter_table("companies") as batch_op:
        batch_op.drop_index("ix_companies_discovery_state")

    with op.batch_alter_table("jobs") as batch_op:
        for idx in [
            "ix_jobs_status_trust", "ix_jobs_status_verified_at",
            "ix_jobs_last_verified_at", "ix_jobs_discovered_at",
            "ix_jobs_company_status", "ix_jobs_dedup_hash",
        ]:
            try:
                batch_op.drop_index(idx)
            except Exception:
                pass
