"""Request and response bodies of the workbench API (/api/...)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
MODEL_NAME = r"^[A-Za-z0-9._\-/:]{1,120}$"
Slot = Literal["primary", "secondary"]


def _email(value: str) -> str:
    value = value.strip()
    if len(value) > 320 or not _EMAIL.match(value):
        raise ValueError("enter a valid email address")
    return value


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ auth
class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=200)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return _email(v)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=128)


class ProfileIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    role: str | None = Field(default=None, max_length=120)
    email: str | None = None

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str | None) -> str | None:
        return None if v is None else _email(v)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(default="", max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(_Out):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    auth_provider: str
    github_login: str | None
    avatar_url: str | None
    has_password: bool = False
    created_at: datetime
    last_login_at: datetime | None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


class ProvidersOut(BaseModel):
    password: bool = True
    github: bool


# ------------------------------------------------------------------ settings
Provider = Literal["gemini", "openai", "anthropic", "azure_openai", "openai_compatible"]
Location = Literal["cloud", "self_hosted"]


class ModelIn(BaseModel):
    """One model for the vault: a cloud provider, or the user's own OpenAI-compatible server."""

    name: str = Field(min_length=1, max_length=80, description="How the model is shown when picking primary/fallback.")
    location: Location = "cloud"
    provider: Provider = "gemini"
    model: str = Field(pattern=MODEL_NAME, description="Model id (Azure: the deployment name).")
    base_url: str | None = Field(default=None, max_length=500,
                                 description="Server URL (own server, Azure endpoint, or an OpenAI-compatible proxy).")
    api_version: str | None = Field(default=None, max_length=40, pattern=r"^[0-9A-Za-z.\-]*$",
                                    description="Azure OpenAI only, e.g. 2024-10-21.")
    api_key: str | None = Field(default=None, max_length=512, description="Omit to keep the stored key.")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("a name is required")
        return value


class ModelTestIn(ModelIn):
    """Test a model before saving it. ``id`` lets an edit reuse the stored key."""

    id: uuid.UUID | None = None


class ModelOut(BaseModel):
    id: uuid.UUID
    name: str
    location: str
    provider: str
    model: str
    base_url: str | None
    api_version: str | None
    api_key_hint: str  # "••••abcd", or "" when no key is stored
    uses_server_key: bool = Field(description="No key stored; the server's preset key for this URL is used.")
    role: Literal["primary", "fallback"] | None
    verified_at: datetime | None
    updated_at: datetime


class CatalogModelOut(_Out):
    """One entry of the model catalog (the master list users pick from)."""

    id: uuid.UUID
    provider: str
    model: str
    label: str
    description: str
    sort_order: int
    is_active: bool


class CatalogModelIn(BaseModel):
    """Admin API: add a model to the catalog."""

    provider: Provider
    model: str = Field(pattern=MODEL_NAME, description="Model id sent to the provider (Azure: deployment name).")
    label: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    sort_order: int = Field(default=100, ge=0, le=100_000)
    is_active: bool = True


class CatalogModelPatch(BaseModel):
    """Admin API: change a catalog entry. The provider and model id cannot change (add a new entry)."""

    label: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    is_active: bool | None = None


class SelfHostedPreset(BaseModel):
    base_url: str
    model: str
    has_key: bool


class ModelVaultOut(BaseModel):
    models: list[ModelOut]
    primary_id: uuid.UUID | None
    fallback_id: uuid.UUID | None
    self_hosted_preset: SelfHostedPreset | None


class ModelRolesIn(BaseModel):
    primary_id: uuid.UUID | None
    fallback_id: uuid.UUID | None = None


class ModelTestOut(BaseModel):
    ok: bool
    message: str


class PreferencesIO(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    theme: Literal["light", "dark", "system"] = "system"
    editor_font_size: int = Field(default=13, ge=10, le=22)
    editor_word_wrap: bool = False
    default_max_repair_iterations: int = Field(default=3, ge=0, le=20)


# ------------------------------------------------------------------ projects
class AssetOut(_Out):
    kind: str
    filename: str
    size_bytes: int
    sha256: str
    created_at: datetime


class RunSummaryOut(_Out):
    id: str
    status: str
    phase: str
    progress: int
    overall_status: str | None
    primary_model: str
    fallback_model: str
    created_at: datetime
    finished_at: datetime | None
    # While paused: {kind: "models" | "restart", message, phase, paused_at, available_at,
    #                models: [{role, model, reason, available_at}]}
    pause: dict | None = None


class ProjectOut(_Out):
    id: uuid.UUID
    name: str
    description: str
    migration_type: str
    source_stack: str
    target_stack: str
    created_at: datetime
    updated_at: datetime
    assets: list[AssetOut] = []
    latest_run: RunSummaryOut | None = None
    run_count: int = 0


class ProjectPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=4000)
    migration_type: str | None = Field(default=None, min_length=1, max_length=300)
    source_stack: str | None = Field(default=None, max_length=300)
    target_stack: str | None = Field(default=None, max_length=300)


class DashboardStatsOut(BaseModel):
    projects: int
    runs: int
    running: int
    passed: int
    partially_verified: int
    failed: int


class SourceFileOut(BaseModel):
    path: str
    size: int


class FileContentOut(BaseModel):
    path: str
    text: str | None
    is_binary: bool = False
    truncated: bool = False


# ------------------------------------------------------------------ runs
class RunCreateIn(BaseModel):
    model_slot: Slot = "primary"
    use_fallback: bool = Field(default=True, description="Fall back to the other configured slot on failure.")
    max_repair_iterations: int | None = Field(default=None, ge=0)


class RunOut(RunSummaryOut):
    project_id: uuid.UUID
    max_repair_iterations: int
    status_reasons: list
    models_used: list
    token_usage: dict
    errors: list
    limitations: list
    started_at: datetime | None
    updated_at: datetime


class RunEventOut(_Out):
    id: int
    ts: datetime
    phase: str
    level: str
    message: str


class RunIterationOut(_Out):
    iteration: int
    kind: str
    is_best: bool
    detail: dict


class TestResultOut(_Out):
    __test__ = False
    name: str
    baseline_result: str
    target_result: str
    generated: bool
    message: str


class FileChangeOut(_Out):
    path: str
    change: str
    plan_action: str
    plan_status: str
    is_binary: bool
    additions: int
    deletions: int


class FileDiffOut(FileChangeOut):
    source_text: str | None
    target_text: str | None


class RunReportOut(BaseModel):
    test_report: dict
    documents: list[str]
