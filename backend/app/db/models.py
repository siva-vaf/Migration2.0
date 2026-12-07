"""PostgreSQL schema of the workbench, organised in four schemas.

* ``identity``  - who uses the platform: users (password and/or GitHub login).
* ``settings``  - per-user configuration: model slots (encrypted API keys) and UI preferences.
* ``workspace`` - projects and the files uploaded for them (source archive, technical document).
* ``migration`` - every run of the core pipeline: status, events, iterations, per-test results,
                  per-file changes, reports and the result archive.

The core engine still works in ``data/jobs/<run id>`` on disk (the sandbox needs real files); this
schema is the system of record that the API and UI read from.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

SCHEMAS = ("identity", "settings", "workspace", "migration")

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def _updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


# ============================================================== identity
class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("auth_provider IN ('password', 'github')", name="auth_provider"),
        Index("uq_users_email_lower", text("lower(email)"), unique=True),
        {"schema": "identity"},
    )

    id: Mapped[uuid.UUID] = _uuid()
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    role: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    password_hash: Mapped[str | None] = mapped_column(String(200))
    auth_provider: Mapped[str] = mapped_column(String(20), nullable=False, default="password")
    github_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    github_login: Mapped[str | None] = mapped_column(String(100))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class GitHubConnection(Base):
    """A user's GitHub account connected for importing repositories. The OAuth token is Fernet-encrypted."""

    __tablename__ = "github_connections"
    __table_args__ = ({"schema": "identity"},)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("identity.users.id", ondelete="CASCADE"), primary_key=True)
    github_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    login: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(320), nullable=False, default="")
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    scopes: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    token_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    connected_at: Mapped[datetime] = _created()


# ============================================================== settings
class ModelCatalogEntry(Base):
    """Master list of the providers' models users may choose from. Read-only for users: new models
    are added directly in this table (see docs/APPLICATION_FLOW.md).

    ``model`` is the id sent to the provider (Azure: the deployment name; own server: the name the
    server serves). Inactive entries are hidden from the list but existing user entries keep working.
    """

    __tablename__ = "model_catalog"
    __table_args__ = (
        UniqueConstraint("provider", "model"),
        CheckConstraint("provider IN ('gemini', 'openai', 'anthropic', 'azure_openai', 'openai_compatible')",
                        name="provider"),
        {"schema": "settings"},
    )

    id: Mapped[uuid.UUID] = _uuid()
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ModelConfiguration(Base):
    """One model in a user's model list ("vault"): a cloud provider or the user's own server.

    Which entry is the primary model and which the fallback is kept in :class:`ModelRoles`.
    """

    __tablename__ = "model_configurations"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        CheckConstraint("provider IN ('gemini', 'openai', 'anthropic', 'azure_openai', 'openai_compatible')",
                        name="provider"),
        CheckConstraint("location IN ('cloud', 'self_hosted')", name="location"),
        {"schema": "settings"},
    )

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("identity.users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    location: Mapped[str] = mapped_column(String(20), nullable=False, default="cloud")
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="gemini")
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(500))
    api_version: Mapped[str | None] = mapped_column(String(40))
    # Empty for a self-hosted server that needs no key.
    api_key_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    api_key_last4: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class ModelRoles(Base):
    """Which of a user's models runs first (primary) and which takes over on failure (fallback)."""

    __tablename__ = "model_roles"
    __table_args__ = ({"schema": "settings"},)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("identity.users.id", ondelete="CASCADE"), primary_key=True)
    primary_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("settings.model_configurations.id", ondelete="SET NULL"))
    fallback_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("settings.model_configurations.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = _updated()


class UserPreference(Base):
    __tablename__ = "user_preferences"
    __table_args__ = (
        CheckConstraint("theme IN ('light', 'dark', 'system')", name="theme"),
        {"schema": "settings"},
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("identity.users.id", ondelete="CASCADE"), primary_key=True)
    theme: Mapped[str] = mapped_column(String(10), nullable=False, default="system")
    editor_font_size: Mapped[int] = mapped_column(Integer, nullable=False, default=13)
    editor_word_wrap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_max_repair_iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    updated_at: Mapped[datetime] = _updated()


# ============================================================== workspace
class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("owner_id", "name"),
        Index("ix_projects_owner_updated", "owner_id", "updated_at"),
        CheckConstraint("source_kind IN ('upload', 'github')", name="source_kind"),
        {"schema": "workspace"},
    )

    id: Mapped[uuid.UUID] = _uuid()
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("identity.users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    migration_type: Mapped[str] = mapped_column(String(300), nullable=False)
    source_stack: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    target_stack: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # Where the code came from: an uploaded ZIP, or a GitHub repository at a branch (and the commit taken).
    source_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="upload", server_default="upload")
    source_repo: Mapped[str | None] = mapped_column(String(200))
    source_branch: Mapped[str | None] = mapped_column(String(255))
    source_commit: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    assets: Mapped[list[ProjectAsset]] = relationship(back_populates="project", cascade="all, delete-orphan",
                                                       passive_deletes=True)
    runs: Mapped[list[Run]] = relationship(back_populates="project", cascade="all, delete-orphan",
                                           passive_deletes=True, order_by="Run.created_at.desc()")


class ProjectAsset(Base):
    """Uploaded inputs, stored in the database (bytea). ``test_archive`` is the optional extra test files,
    kept as uploaded; they are also merged into ``source_archive``, which is what runs use."""

    __tablename__ = "project_assets"
    __table_args__ = (
        UniqueConstraint("project_id", "kind"),
        CheckConstraint("kind IN ('source_archive', 'technical_document', 'test_archive')", name="kind"),
        {"schema": "workspace"},
    )

    id: Mapped[uuid.UUID] = _uuid()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspace.projects.id", ondelete="CASCADE"),
                                                  nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = _created()

    project: Mapped[Project] = relationship(back_populates="assets")


# ============================================================== migration
class Run(Base):
    """One execution of the core pipeline. ``id`` is the core job id (32 hex chars)."""

    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'paused', 'completed', 'failed')", name="status"),
        CheckConstraint("overall_status IS NULL OR overall_status IN ('PASSED', 'PARTIALLY_VERIFIED', 'FAILED')",
                        name="overall_status"),
        Index("ix_runs_project_created", "project_id", "created_at"),
        {"schema": "migration"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspace.projects.id", ondelete="CASCADE"),
                                                  nullable=False)
    started_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("identity.users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    phase: Mapped[str] = mapped_column(String(40), nullable=False, default="queued")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overall_status: Mapped[str | None] = mapped_column(String(30))
    status_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    primary_model: Mapped[str] = mapped_column(String(120), nullable=False)
    fallback_model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    models_used: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    max_repair_iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    token_usage: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    errors: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    limitations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # While paused: why, since when, at which step, and per model when it is expected back.
    pause: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _updated()

    project: Mapped[Project] = relationship(back_populates="runs")


class RunEvent(Base):
    __tablename__ = "run_events"
    __table_args__ = (Index("ix_run_events_run_id_id", "run_id", "id"), {"schema": "migration"})

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("migration.runs.id", ondelete="CASCADE"), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    phase: Mapped[str] = mapped_column(String(40), nullable=False)
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)


class RunIteration(Base):
    """Score of one build-and-test round (initial, each repair, re-migration)."""

    __tablename__ = "run_iterations"
    __table_args__ = (UniqueConstraint("run_id", "iteration"), {"schema": "migration"})

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("migration.runs.id", ondelete="CASCADE"), nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    is_best: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class TestResult(Base):
    __tablename__ = "test_results"
    __table_args__ = (UniqueConstraint("run_id", "name"), {"schema": "migration"})
    __test__ = False  # not a pytest class

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("migration.runs.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    baseline_result: Mapped[str] = mapped_column(String(20), nullable=False)
    target_result: Mapped[str] = mapped_column(String(20), nullable=False)
    generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")


class FileChange(Base):
    """Every file of the result: what the plan did with it and both versions for the diff view."""

    __tablename__ = "file_changes"
    __table_args__ = (
        UniqueConstraint("run_id", "path"),
        CheckConstraint("change IN ('added', 'modified', 'deleted', 'unchanged')", name="change"),
        {"schema": "migration"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("migration.runs.id", ondelete="CASCADE"), nullable=False)
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    change: Mapped[str] = mapped_column(String(10), nullable=False)
    plan_action: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    plan_status: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    is_binary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    additions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deletions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_text: Mapped[str | None] = mapped_column(Text)
    target_text: Mapped[str | None] = mapped_column(Text)


class RunReport(Base):
    __tablename__ = "run_reports"
    __table_args__ = ({"schema": "migration"},)

    run_id: Mapped[str] = mapped_column(ForeignKey("migration.runs.id", ondelete="CASCADE"), primary_key=True)
    test_report: Mapped[dict] = mapped_column(JSONB, nullable=False)
    documents: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)  # name -> markdown/patch text
    created_at: Mapped[datetime] = _created()


class RunArtifact(Base):
    __tablename__ = "run_artifacts"
    __table_args__ = (
        UniqueConstraint("run_id", "kind"),
        CheckConstraint("kind IN ('result_archive')", name="kind"),
        {"schema": "migration"},
    )

    id: Mapped[uuid.UUID] = _uuid()
    run_id: Mapped[str] = mapped_column(ForeignKey("migration.runs.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = _created()
