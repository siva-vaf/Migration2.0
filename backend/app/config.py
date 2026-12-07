"""Application settings (environment variables prefixed with ``MIG_``)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1024 * 1024
# backend/.env, found no matter which folder the server is started from.
BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """All tunable limits and budgets. Every field can be set via ``MIG_<FIELD_NAME>``."""

    model_config = SettingsConfigDict(env_prefix="MIG_", env_file=ENV_FILE, extra="ignore", populate_by_name=True)

    # Storage
    data_dir: Path = Field(default=Path("data"), description="Root for job folders (data/jobs/{id}).")

    # PostgreSQL (workbench: users, projects, runs, reports). Empty db_name = database features off.
    db_user: str = Field(default="postgres", validation_alias=AliasChoices("LOCAL_DB_USER", "MIG_DB_USER"))
    db_password: str = Field(default="", validation_alias=AliasChoices("LOCAL_DB_PASSWORD", "MIG_DB_PASSWORD"))
    db_host: str = Field(default="127.0.0.1", validation_alias=AliasChoices("LOCAL_DB_HOST", "MIG_DB_HOST"))
    db_port: int = Field(default=5432, validation_alias=AliasChoices("LOCAL_DB_PORT", "MIG_DB_PORT"))
    db_name: str = Field(default="", validation_alias=AliasChoices("LOCAL_DB_NAME", "MIG_DB_NAME"))
    db_auto_migrate: bool = Field(default=True, description="Apply Alembic migrations on startup.")

    # Auth & secrets
    jwt_secret: str = Field(default="", description="HMAC secret for login tokens (required with a database).")
    jwt_expire_minutes: int = 12 * 60
    secrets_key: str = Field(default="", description="Fernet key that encrypts stored model API keys.")
    github_client_id: str = ""
    github_client_secret: str = ""
    frontend_url: str = Field(default="http://localhost:8010", description="Where GitHub login returns to.")
    public_api_url: str = Field(default="http://127.0.0.1:8020", description="Public base URL of this API.")
    keep_job_files: bool = Field(
        default=False,
        description="Keep data/jobs/<run id> after a workbench run's results are saved in the database.",
    )

    # HTTP
    cors_origins: str = Field(
        default="",
        description="Comma-separated browser origins allowed to call the API (e.g. a built frontend). Empty = no CORS.",
    )

    # Upload limits
    max_zip_mb: int = 200
    max_pdf_mb: int = 25
    max_uncompressed_mb: int = 1024
    max_zip_entries: int = 20_000
    max_single_file_mb: int = 200

    # Execution
    command_timeout_s: int = 600
    venv_system_site_packages: bool = Field(
        default=False,
        description="Create job venvs with --system-site-packages (offline tests/dev only; weakens isolation).",
    )
    rlimit_cpu_s: int = 1200
    rlimit_memory_mb: int = 4096
    rlimit_fsize_mb: int = 1024

    # Jobs / orchestration
    max_concurrent_jobs: int = 2
    migration_concurrency: int = 4
    default_max_repair_iterations: int = 3
    max_repair_iterations_cap: int = 6
    job_time_budget_s: int = 4 * 3600
    recent_events: int = 20
    min_existing_test_files: int = 1

    # LLM
    fallback_model: str = Field(
        default="",
        description="Fallback Gemini model used when a job does not name one (empty = no fallback).",
    )
    token_budget: int = 3_000_000
    llm_max_retries: int = 5
    llm_json_retries: int = 2
    llm_temperature: float = 0.2
    llm_backoff_base_s: float = 1.0
    llm_request_timeout_s: float = 600.0
    llm_validate_timeout_s: float = 30.0
    validate_llm_on_submit: bool = True

    # A self-hosted OpenAI-compatible server (vLLM, Ollama ...) offered to every user as a preset in
    # Settings -> AI Models -> Your own server. The key never leaves the server.
    vllm_base_url: str = Field(default="", validation_alias=AliasChoices("VLLM_BASE_URL", "MIG_VLLM_BASE_URL"))
    vllm_api_key: str = Field(default="", validation_alias=AliasChoices("VLLM_API_KEY", "MIG_VLLM_API_KEY"))
    vllm_model: str = Field(default="", validation_alias=AliasChoices("VLLM_MODEL", "MIG_VLLM_MODEL"))

    # Token for the admin API that manages the model catalog (/api/admin/model-catalog), sent as the
    # X-Admin-Token header. Empty: the admin API is switched off. Users can only pick from the catalog.
    admin_api_token: str = Field(default="", validation_alias=AliasChoices("ADMIN_API_TOKEN", "MIG_ADMIN_API_TOKEN"))

    # Document / prompt sizing
    doc_chunk_chars: int = 4000
    doc_summary_threshold_chars: int = 24_000
    doc_summary_max_chunks: int = 12
    doc_excerpt_chunks: int = 3
    max_file_chars_per_call: int = 60_000
    max_log_chars_for_llm: int = 12_000

    # Repair strategy
    repair_whole_project_tokens: int = Field(
        default=60_000, description="If all target text files fit in this many tokens, repair sees the whole project."
    )
    static_check: bool = True
    import_check_timeout_s: int = 120

    @property
    def db_enabled(self) -> bool:
        return bool(self.db_name.strip())

    @property
    def database_url(self):
        """SQLAlchemy URL (psycopg 3 driver); the password is never logged."""
        from sqlalchemy import URL

        return URL.create("postgresql+psycopg", username=self.db_user, password=self.db_password or None,
                          host=self.db_host, port=self.db_port, database=self.db_name)

    @property
    def github_enabled(self) -> bool:
        return bool(self.github_client_id and self.github_client_secret)

    @property
    def cors_origin_list(self) -> list[str]:
        """``cors_origins`` split into a list, without blanks."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def jobs_dir(self) -> Path:
        """Directory holding one sub-folder per job (a relative ``data_dir`` is resolved against backend/)."""
        root = Path(self.data_dir)
        return (root if root.is_absolute() else BACKEND_DIR / root) / "jobs"

    @property
    def projects_dir(self) -> Path:
        """Copies of each project's uploaded files, kept until the project is deleted (data/projects/{id})."""
        root = Path(self.data_dir)
        return (root if root.is_absolute() else BACKEND_DIR / root) / "projects"


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
