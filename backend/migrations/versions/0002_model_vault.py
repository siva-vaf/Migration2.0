"""model vault: any provider, any number of models, primary/fallback chosen from the list

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06 15:00:00

Each row of settings.model_configurations becomes one named entry (cloud provider or the user's own
server); the old fixed slots move to settings.model_roles (primary -> primary_id, secondary -> fallback_id).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

T = "model_configurations"
S = "settings"
PROVIDERS = "provider IN ('gemini', 'openai', 'anthropic', 'azure_openai', 'openai_compatible')"


def upgrade() -> None:
    op.add_column(T, sa.Column("name", sa.String(80), nullable=True), schema=S)
    op.add_column(T, sa.Column("location", sa.String(20), nullable=False, server_default="cloud"), schema=S)
    op.add_column(T, sa.Column("base_url", sa.String(500), nullable=True), schema=S)
    op.add_column(T, sa.Column("api_version", sa.String(40), nullable=True), schema=S)
    op.alter_column(T, "api_key_encrypted", nullable=True, schema=S)

    op.create_table(
        "model_roles",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("primary_id", sa.UUID(), nullable=True),
        sa.Column("fallback_id", sa.UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["identity.users.id"], name=op.f("fk_model_roles_user_id_users"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["primary_id"], [f"{S}.{T}.id"], name=op.f("fk_model_roles_primary_id_model_configurations"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["fallback_id"], [f"{S}.{T}.id"], name=op.f("fk_model_roles_fallback_id_model_configurations"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_model_roles")),
        schema=S,
    )

    # Existing slots: name each entry after its model (suffix when both slots use the same model),
    # and keep them as primary / fallback.
    op.execute(f"""
        UPDATE {S}.{T} AS m SET name = CASE
            WHEN m.slot = 'secondary' AND EXISTS (
                SELECT 1 FROM {S}.{T} o WHERE o.user_id = m.user_id AND o.slot = 'primary' AND o.model = m.model)
            THEN left(m.model, 69) || ' (fallback)'
            ELSE m.model END
    """)
    op.execute(f"""
        INSERT INTO {S}.model_roles (user_id, primary_id, fallback_id)
        SELECT user_id,
               max(id::text) FILTER (WHERE slot = 'primary')::uuid,
               max(id::text) FILTER (WHERE slot = 'secondary')::uuid
        FROM {S}.{T} GROUP BY user_id
    """)

    op.alter_column(T, "name", nullable=False, schema=S)
    op.drop_constraint(op.f("uq_model_configurations_user_id_slot"), T, schema=S, type_="unique")
    op.drop_constraint(op.f("ck_model_configurations_slot"), T, schema=S, type_="check")
    op.drop_constraint(op.f("ck_model_configurations_provider"), T, schema=S, type_="check")
    op.drop_column(T, "slot", schema=S)
    op.create_unique_constraint(op.f("uq_model_configurations_user_id_name"), T, ["user_id", "name"], schema=S)
    op.create_check_constraint(op.f("ck_model_configurations_provider"), T, PROVIDERS, schema=S)
    op.create_check_constraint(op.f("ck_model_configurations_location"), T, "location IN ('cloud', 'self_hosted')",
                               schema=S)


def downgrade() -> None:
    # Only the primary and fallback survive a downgrade (as the old slots); other entries are removed.
    op.add_column(T, sa.Column("slot", sa.String(20), nullable=True), schema=S)
    op.execute(f"UPDATE {S}.{T} m SET slot = 'primary' FROM {S}.model_roles r WHERE r.primary_id = m.id")
    op.execute(f"UPDATE {S}.{T} m SET slot = 'secondary' FROM {S}.model_roles r "
               f"WHERE r.fallback_id = m.id AND m.slot IS NULL")
    op.execute(f"DELETE FROM {S}.{T} WHERE slot IS NULL OR provider <> 'gemini' OR api_key_encrypted IS NULL")
    op.drop_table("model_roles", schema=S)
    op.drop_constraint(op.f("ck_model_configurations_location"), T, schema=S, type_="check")
    op.drop_constraint(op.f("ck_model_configurations_provider"), T, schema=S, type_="check")
    op.drop_constraint(op.f("uq_model_configurations_user_id_name"), T, schema=S, type_="unique")
    op.alter_column(T, "slot", nullable=False, schema=S)
    op.alter_column(T, "api_key_encrypted", nullable=False, schema=S)
    for column in ("name", "location", "base_url", "api_version"):
        op.drop_column(T, column, schema=S)
    op.create_check_constraint(op.f("ck_model_configurations_provider"), T, "provider IN ('gemini')", schema=S)
    op.create_check_constraint(op.f("ck_model_configurations_slot"), T, "slot IN ('primary', 'secondary')", schema=S)
    op.create_unique_constraint(op.f("uq_model_configurations_user_id_slot"), T, ["user_id", "slot"], schema=S)
