"""projects can import their code from a connected GitHub repository; optional extra test files

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-07 15:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

W = "workspace"


def upgrade() -> None:
    op.create_table(
        "github_connections",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("github_id", sa.BigInteger(), nullable=False),
        sa.Column("login", sa.String(100), nullable=False),
        sa.Column("name", sa.String(200), nullable=False, server_default=""),
        sa.Column("email", sa.String(320), nullable=False, server_default=""),
        sa.Column("avatar_url", sa.String(500), nullable=True),
        sa.Column("scopes", sa.String(300), nullable=False, server_default=""),
        sa.Column("token_encrypted", sa.LargeBinary(), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["identity.users.id"], name=op.f("fk_github_connections_user_id_users"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_github_connections")),
        schema="identity",
    )
    op.add_column("projects", sa.Column("source_kind", sa.String(20), nullable=False, server_default="upload"),
                  schema=W)
    op.add_column("projects", sa.Column("source_repo", sa.String(200), nullable=True), schema=W)
    op.add_column("projects", sa.Column("source_branch", sa.String(255), nullable=True), schema=W)
    op.add_column("projects", sa.Column("source_commit", sa.String(40), nullable=True), schema=W)
    op.create_check_constraint(op.f("ck_projects_source_kind"), "projects", "source_kind IN ('upload', 'github')",
                               schema=W)
    op.drop_constraint(op.f("ck_project_assets_kind"), "project_assets", schema=W, type_="check")
    op.create_check_constraint(op.f("ck_project_assets_kind"), "project_assets",
                               "kind IN ('source_archive', 'technical_document', 'test_archive')", schema=W)


def downgrade() -> None:
    op.execute(f"DELETE FROM {W}.project_assets WHERE kind = 'test_archive'")
    op.drop_constraint(op.f("ck_project_assets_kind"), "project_assets", schema=W, type_="check")
    op.create_check_constraint(op.f("ck_project_assets_kind"), "project_assets",
                               "kind IN ('source_archive', 'technical_document')", schema=W)
    op.drop_constraint(op.f("ck_projects_source_kind"), "projects", schema=W, type_="check")
    for column in ("source_commit", "source_branch", "source_repo", "source_kind"):
        op.drop_column("projects", column, schema=W)
    op.drop_table("github_connections", schema="identity")
