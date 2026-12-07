"""model catalog: the master list of providers' models that users choose from

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07 12:00:00

Users can no longer type any model id: they pick from settings.model_catalog, which has no API for
changes: new models are inserted into the table directly. Seeded with the models the app suggested so far, plus every (provider, model) already in
a user's model list, so existing entries stay valid.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

S = "settings"
PROVIDERS = "provider IN ('gemini', 'openai', 'anthropic', 'azure_openai', 'openai_compatible')"

SEED = [  # provider, model, label, description, sort order
    ("anthropic", "claude-opus-5-5", "Claude Opus 5.5", "Most capable", 10),
    ("anthropic", "claude-sonnet-5-5", "Claude Sonnet 5.5", "Balanced speed and quality", 20),
    ("anthropic", "claude-haiku-5-5", "Claude Haiku 5.5", "Fastest, lowest cost", 30),
    ("openai", "gpt-4.1", "GPT-4.1", "General purpose", 10),
    ("openai", "gpt-4.1-mini", "GPT-4.1 mini", "Faster, lower cost", 20),
    ("openai", "gpt-4o", "GPT-4o", "General purpose", 30),
    ("gemini", "gemini-2.5-pro", "Gemini 2.5 Pro", "Best migration quality, slower", 10),
    ("gemini", "gemini-2.5-flash", "Gemini 2.5 Flash", "Balanced", 20),
    ("gemini", "gemini-2.5-flash-lite", "Gemini 2.5 Flash Lite", "Fastest, lowest quality", 30),
]


def upgrade() -> None:
    op.create_table(
        "model_catalog",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("description", sa.String(300), nullable=False, server_default=""),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(PROVIDERS, name=op.f("ck_model_catalog_provider")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_catalog")),
        sa.UniqueConstraint("provider", "model", name=op.f("uq_model_catalog_provider_model")),
        schema=S,
    )
    values = ", ".join(f"('{p}', '{m}', '{label}', '{d}', {o})" for p, m, label, d, o in SEED)
    op.execute(f"INSERT INTO {S}.model_catalog (id, provider, model, label, description, sort_order) "
               f"SELECT gen_random_uuid(), v.* FROM (VALUES {values}) AS v(provider, model, label, description, sort_order)")
    op.execute(f"""
        INSERT INTO {S}.model_catalog (id, provider, model, label, description, sort_order)
        SELECT gen_random_uuid(), provider, model, model, 'Already used in a model list', 500
        FROM (SELECT DISTINCT provider, model FROM {S}.model_configurations) used
        ON CONFLICT (provider, model) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_table("model_catalog", schema=S)
