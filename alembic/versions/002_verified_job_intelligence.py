"""Verified Job Intelligence — trust score, official URL, company discovery fields.

Revision ID: 002_verified_job_intelligence
Revises: 001_initial
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002_verified_job_intelligence"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── jobs ────────────────────────────────────────────────────────────────
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.add_column(sa.Column("trust_score", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("official_job_url", sa.String(2048), nullable=True))
        batch_op.add_column(sa.Column("job_fingerprint", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("verification_notes", sa.Text(), nullable=True))
        batch_op.create_index("ix_jobs_trust_score", ["trust_score"])
        batch_op.create_index("ix_jobs_job_fingerprint", ["job_fingerprint"])

    # ── companies ───────────────────────────────────────────────────────────
    with op.batch_alter_table("companies") as batch_op:
        batch_op.add_column(sa.Column("official_careers_url", sa.String(1024), nullable=True))
        batch_op.add_column(sa.Column("discovery_state", sa.String(32), nullable=True))
        batch_op.add_column(
            sa.Column("discovery_attempted_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_index("ix_jobs_trust_score")
        batch_op.drop_index("ix_jobs_job_fingerprint")
        for col in ("trust_score", "official_job_url", "job_fingerprint",
                    "last_verified_at", "verification_notes"):
            batch_op.drop_column(col)

    with op.batch_alter_table("companies") as batch_op:
        for col in ("official_careers_url", "discovery_state", "discovery_attempted_at"):
            batch_op.drop_column(col)
