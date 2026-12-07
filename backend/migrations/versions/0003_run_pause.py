"""runs can pause when every model is unavailable, and resume from their LangGraph checkpoint

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-07 10:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

T = "runs"
S = "migration"


def upgrade() -> None:
    op.add_column(T, sa.Column("pause", postgresql.JSONB(astext_type=sa.Text()), nullable=True), schema=S)
    op.drop_constraint(op.f("ck_runs_status"), T, schema=S, type_="check")
    op.create_check_constraint(op.f("ck_runs_status"), T,
                               "status IN ('queued', 'running', 'paused', 'completed', 'failed')", schema=S)


def downgrade() -> None:
    # A paused run cannot continue without this revision: it ends as failed.
    op.execute(f"UPDATE {S}.{T} SET status = 'failed', phase = 'done', overall_status = 'FAILED', "
               "errors = errors || '[\"Run was paused when the database was downgraded.\"]'::jsonb "
               "WHERE status = 'paused'")
    op.drop_constraint(op.f("ck_runs_status"), T, schema=S, type_="check")
    op.create_check_constraint(op.f("ck_runs_status"), T, "status IN ('queued', 'running', 'completed', 'failed')",
                               schema=S)
    op.drop_column(T, "pause", schema=S)
