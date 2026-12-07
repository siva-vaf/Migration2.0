"""Pydantic v2 models: agent artifacts (LLM response schemas), report schema and API models.

Every LLM response is validated against one of the artifact models below before
it is used anywhere. Model output is untrusted until validated.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TestOutcome = Literal["passed", "failed", "error", "skipped"]
CompareOutcome = Literal["passed", "failed", "error", "skipped", "not_run", "missing"]
OverallStatus = Literal["PASSED", "PARTIALLY_VERIFIED", "FAILED"]
FailureCategory = Literal["migration_defect", "test_defect", "source_defect", "environment", "missing_evidence"]
# Categories the repair loop acts on: wrong migrated code, or a wrong GENERATED test.
REPAIRABLE_CATEGORIES = frozenset({"migration_defect", "test_defect"})
TaskAction = Literal["migrate", "create", "delete", "copy_unchanged"]


# --------------------------------------------------------------------------- artifacts
class Runbook(BaseModel):
    """Commands to set up, build and test a project. Only allowlisted executables are run."""

    setup: list[str] = Field(default_factory=list)
    build: list[str] = Field(default_factory=list)
    test: list[str] = Field(default_factory=list)
    static_check: list[str] = Field(
        default_factory=list,
        description="Fast compile/typecheck commands run before tests, e.g. 'npx tsc --noEmit', 'node --check src/app.js', "
                    "'mvn -q compile', 'go vet ./...', 'dotnet build'. Optional for Python (built-in checks run anyway).",
    )
    junit_globs: list[str] = Field(default_factory=list, description="Globs of JUnit XML files produced by tests.")


class DocSummary(BaseModel):
    """Condensed technical guidance document."""

    summary: str
    key_points: list[str] = Field(default_factory=list)


class DiscoveryResult(BaseModel):
    """LLM confirmation of the source stack plus a proposed source runbook."""

    source_stack: str
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    entry_points: list[str] = Field(default_factory=list)
    runbook: Runbook = Field(default_factory=Runbook)
    notes: list[str] = Field(default_factory=list)


class Blueprint(BaseModel):
    """Architecture description of one side (source or target) of the migration."""

    summary: str = ""
    modules: list[str] = Field(default_factory=list)
    api_contracts: list[str] = Field(default_factory=list)
    data_access: list[str] = Field(default_factory=list)
    auth: list[str] = Field(default_factory=list)
    config: list[str] = Field(default_factory=list)
    integrations: list[str] = Field(default_factory=list)


class Risk(BaseModel):
    title: str
    severity: Literal["low", "medium", "high"] = "medium"
    description: str = ""
    mitigation: str = ""


class ArchitectureResult(BaseModel):
    target_stack: str
    source_blueprint: Blueprint
    target_blueprint: Blueprint
    risks: list[Risk] = Field(default_factory=list)


class Prerequisite(BaseModel):
    tool: str = Field(description="What to install, e.g. 'Java (JDK)'.")
    version: str = Field(default="", description="The version the migrated project needs, e.g. '21'.")
    install: str = Field(default="", description="How to get it, e.g. an official download page or package-manager command.")


class ManualStep(BaseModel):
    title: str
    commands: list[str] = Field(default_factory=list, description="Shell commands, run from the project root.")
    explanation: str = Field(default="", description="What the step does and what the user should see.")


class ManualCheck(BaseModel):
    what: str = Field(description="The behaviour to verify, e.g. 'Create an order'.")
    how: str = Field(description="Exactly how: a request with method, path and body, a page to open, a command.")
    expected: str = Field(description="What a correct migration shows.")


class Troubleshooting(BaseModel):
    problem: str
    fix: str


class ManualTestGuide(BaseModel):
    """Instructions to build, test and check the migrated project on the user's own machine."""

    overview: str = Field(description="Two or three sentences: what the project is and why it is tested by hand.")
    prerequisites: list[Prerequisite] = Field(default_factory=list)
    setup: list[ManualStep] = Field(default_factory=list, description="Unpack, configure (.env, database), install dependencies.")
    build: list[ManualStep] = Field(default_factory=list)
    automated_tests: list[ManualStep] = Field(default_factory=list, description="Running the project's test suite.")
    run_application: list[ManualStep] = Field(default_factory=list, description="Starting the app, if it is runnable.")
    checks: list[ManualCheck] = Field(default_factory=list, description="Behaviour to verify by hand after migration.")
    troubleshooting: list[Troubleshooting] = Field(default_factory=list)


class PlanTask(BaseModel):
    id: str
    action: TaskAction
    source_path: str = ""
    target_path: str = ""
    depends_on: list[str] = Field(default_factory=list)
    description: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)


class DependencyChange(BaseModel):
    name: str
    change: Literal["added", "removed", "upgraded", "replaced", "unchanged"]
    from_version: str = ""
    to_version: str = ""
    note: str = ""


SharedKind = Literal["module", "class", "function", "config", "constant", "route", "other"]


class SharedItem(BaseModel):
    """One thing several files share. Generic: the model fills these in for whatever project is uploaded."""

    kind: SharedKind
    name: str = Field(description="Identifier as used in code, e.g. 'get_db', 'ApiError', 'API_TOKEN', 'GET /customers'.")
    file: str = Field(default="", description="Target file that DEFINES it (relative path).")
    signature: str = Field(default="", description="Function/class signature, or the shape of a config/constant/route.")
    usage_rule: str = Field(default="", description="How every other file must use it.")


class SharedContract(BaseModel):
    """Binding cross-file contract produced by planning and enforced in every migration/repair prompt."""

    entry_point: str = Field(
        default="",
        description="How the program/library is loaded, e.g. Python 'package.module:factory' or a JS/Java entry file.",
    )
    items: list[SharedItem] = Field(default_factory=list)
    conventions: list[str] = Field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.entry_point or self.items or self.conventions)


class PlanResult(BaseModel):
    tasks: list[PlanTask]
    target_runbook: Runbook
    shared_interfaces: SharedContract = Field(default_factory=SharedContract)
    dependency_changes: list[DependencyChange] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FileMigrationResult(BaseModel):
    content: str
    rationale: str = ""
    notes: list[str] = Field(default_factory=list)


class GeneratedTestFile(BaseModel):
    path: str
    content: str
    rationale: str = ""


class TestGenerationResult(BaseModel):
    __test__ = False
    files: list[GeneratedTestFile] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class FailureClassification(BaseModel):
    test_name: str
    category: FailureCategory
    explanation: str = ""
    suspected_files: list[str] = Field(default_factory=list)


class RootCauseResult(BaseModel):
    items: list[FailureClassification] = Field(default_factory=list)


class ContractMismatch(BaseModel):
    file: str
    item: str = Field(description="Name of the contract item that is violated.")
    problem: str
    line: int = 0


class ContractCheckResult(BaseModel):
    mismatches: list[ContractMismatch] = Field(default_factory=list)


class FilePatch(BaseModel):
    path: str
    content: str
    rationale: str = ""


class RepairResult(BaseModel):
    patches: list[FilePatch] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- report
class TestTotals(BaseModel):
    __test__ = False
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0


class BaselineSection(BaseModel):
    available: bool
    reason: str = ""
    totals: TestTotals = Field(default_factory=TestTotals)


class TargetSection(BaseModel):
    build_ok: bool
    totals: TestTotals = Field(default_factory=TestTotals)


class PerTestEntry(BaseModel):
    name: str
    baseline_result: CompareOutcome
    target_result: CompareOutcome
    generated: bool = False


class CommandRecord(BaseModel):
    cmd: str
    exit_code: int | None
    duration_s: float
    phase: str = ""
    timed_out: bool = False
    log: str = ""
    not_found: bool = False


class RejectedCommand(BaseModel):
    cmd: str
    reason: str
    phase: str = ""


class RepairIterationRecord(BaseModel):
    iteration: int
    kind: str = "repair"
    failures_addressed: list[str] = Field(default_factory=list)
    files_changed: list[str] = Field(default_factory=list)
    rejected_patches: list[str] = Field(default_factory=list)
    rolled_back: bool = False
    notes: list[str] = Field(default_factory=list)


class IterationRecord(BaseModel):
    """Score of one build/test run (iteration 0 = first migration result)."""

    iteration: int
    kind: Literal["initial", "repair", "remigration"]
    build_ok: bool
    static_ok: bool
    static_issues: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    total: int = 0
    error_groups: int = 0
    tokens_used: int = 0
    tokens_cumulative: int = 0
    rolled_back: bool = False
    is_best: bool = False
    note: str = ""


class TestModification(BaseModel):
    __test__ = False
    path: str
    phase: str
    reason: str = ""


class TokenUsageReport(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0
    budget: int = 0


class FixSuggestion(BaseModel):
    """A problem found in the run and how the user can solve it. Built deterministically from run data."""

    severity: Literal["high", "medium", "low"]
    title: str
    problem: str = ""
    steps: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)


class TestReport(BaseModel):
    """Schema of ``reports/test_report.json``."""

    __test__ = False
    job_id: str
    migration_type: str
    source_stack: str
    target_stack: str
    model: str
    fallback_model: str = ""
    models_used: list[str] = Field(default_factory=list)
    overall_status: OverallStatus
    status_reasons: list[str] = Field(default_factory=list)
    baseline: BaselineSection
    target: TargetSection
    per_test: list[PerTestEntry] = Field(default_factory=list)
    generated_tests: list[str] = Field(default_factory=list)
    commands_executed: list[CommandRecord] = Field(default_factory=list)
    rejected_commands: list[RejectedCommand] = Field(default_factory=list)
    repair_iterations: list[RepairIterationRecord] = Field(default_factory=list)
    test_modifications: list[TestModification] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    iterations: list[IterationRecord] = Field(default_factory=list)
    best_iteration: int | None = None
    token_usage: TokenUsageReport = Field(default_factory=TokenUsageReport)
    fix_suggestions: list[FixSuggestion] = Field(default_factory=list)
    missing_tools: list[str] = Field(
        default_factory=list,
        description="Tools (e.g. 'Java (JDK)') that are not installed where the backend runs, so their commands could not run.",
    )
    created_at: str = ""
    started_at: str = ""
    finished_at: str = ""


# --------------------------------------------------------------------------- API
JobStatus = Literal["queued", "running", "completed", "failed"]


class SubmitResponse(BaseModel):
    job_id: str
    status: JobStatus
    links: dict[str, str]


class JobEvent(BaseModel):
    ts: str
    phase: str
    level: str = "info"
    message: str


class JobStatusResponse(BaseModel):
    job_id: str
    status: JobStatus
    phase: str
    progress: int
    overall_status: OverallStatus | None = None
    migration_type: str = ""
    created_at: str = ""
    updated_at: str = ""
    errors: list[str] = Field(default_factory=list)
    recent_events: list[JobEvent] = Field(default_factory=list)
    links: dict[str, str] = Field(default_factory=dict)
