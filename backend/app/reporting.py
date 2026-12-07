"""Report construction: per-test comparison, test_report.json and the Markdown reports."""

from __future__ import annotations

import json
from pathlib import PurePosixPath

from app.schemas import (
    BaselineSection,
    CommandRecord,
    FixSuggestion,
    IterationRecord,
    ManualStep,
    ManualTestGuide,
    PerTestEntry,
    Prerequisite,
    RejectedCommand,
    RepairIterationRecord,
    TargetSection,
    TestModification,
    TestReport,
    TestTotals,
    TokenUsageReport,
)
from app.tools.junit_parser import totals_of


def _module_prefix(path: str) -> str:
    p = PurePosixPath(path)
    return ".".join(p.with_suffix("").parts)


def is_generated_test(name: str, generated_files: list[str]) -> bool:
    """Map a JUnit test name back to a generated test file (Python module prefix or file stem)."""
    for path in generated_files:
        prefix = _module_prefix(path)
        if name.startswith(prefix + "::") or name.startswith(prefix + "."):
            return True
        stem = PurePosixPath(path).stem
        if stem and (f"{stem}::" in name or f".{stem}." in name or name.startswith(f"{stem}.")):
            return True
    return False


def compare_tests(baseline: dict, target_run: dict, generated_files: list[str]) -> list[PerTestEntry]:
    """Per-test baseline vs target comparison.

    Tests that existed in a usable baseline but are absent from a target run that did
    produce results are ``missing`` (a deleted test can never look like a pass).
    """
    base_tests = {t["name"]: t["outcome"] for t in (baseline.get("tests") or [])} if baseline.get("available") else {}
    tgt_tests = {t["name"]: t["outcome"] for t in (target_run.get("tests") or [])}
    target_has_results = bool(tgt_tests)
    entries: list[PerTestEntry] = []
    for name in sorted(set(base_tests) | set(tgt_tests)):
        if name in tgt_tests:
            target_result = tgt_tests[name]
        else:
            target_result = "missing" if target_has_results else "not_run"
        entries.append(PerTestEntry(
            name=name,
            baseline_result=base_tests.get(name, "not_run"),
            target_result=target_result,
            generated=is_generated_test(name, generated_files),
        ))
    return entries


# Executable -> the tool a user has to install for it.
_TOOL_NAMES = {
    "java": "Java (JDK)", "javac": "Java (JDK)", "mvn": "Maven", "gradle": "Gradle",
    "./mvnw": "Maven wrapper (mvnw)", "./gradlew": "Gradle wrapper (gradlew)",
    "node": "Node.js", "npm": "Node.js (npm)", "npx": "Node.js (npx)", "yarn": "Yarn", "pnpm": "pnpm",
    "python": "Python", "python3": "Python", "pip": "Python (pip)", "pip3": "Python (pip)", "pytest": "pytest",
    "go": "Go", "dotnet": ".NET SDK", "cargo": "Rust (cargo)", "make": "make",
}


def tool_name(cmd: str) -> str:
    """The tool behind a command, in words a user can search for (``mvn -q test`` -> ``Maven``)."""
    exe = (cmd.split() or [""])[0]
    if exe.startswith("./"):
        return _TOOL_NAMES.get(exe, exe)
    base = exe.replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe").removesuffix(".cmd")
    if base.startswith("python3."):
        return f"Python {base[6:]}"
    return _TOOL_NAMES.get(base, base or "a required tool")


def missing_tools_of(commands: list[dict]) -> list[str]:
    """Tools whose commands could not start because they are not installed where the backend runs."""
    return list(dict.fromkeys(tool_name(c.get("cmd") or "") for c in commands if c.get("not_found")))


def missing_tools_title(tools: list[str]) -> str:
    names = ", ".join(tools[:-1]) + f" and {tools[-1]}" if len(tools) > 1 else tools[0]
    return f"{names} {'are' if len(tools) > 1 else 'is'} not available on the server"


def missing_tools_text(tools: list[str]) -> str:
    return (f"{missing_tools_title(tools)}, so this code could not be tested here. "
            "Download the code to your machine and test it manually.")


def _missing_tools_md(report: TestReport) -> list[str]:
    return [f"> **{missing_tools_text(report.missing_tools)}**", ""] if report.missing_tools else []


def _iteration_records(state: dict) -> list[IterationRecord]:
    best = (state.get("best") or {}).get("iteration")
    return [IterationRecord(**{**it, "is_best": it["iteration"] == best}) for it in state.get("iterations") or []]


def build_test_report(state: dict, *, overall_status: str, reasons: list[str], token_usage: TokenUsageReport,
                      finished_at: str, models_used: list[str] | None = None) -> TestReport:
    """Assemble the machine-readable report from the final graph state."""
    baseline = state.get("baseline_run") or {}
    target_run = state.get("target_run") or {}
    per_test = [PerTestEntry(**p) for p in state.get("per_test") or []]
    raw_commands = state.get("commands_executed") or []
    commands = [CommandRecord(**{k: c.get(k) for k in ("cmd", "exit_code", "duration_s", "phase", "timed_out", "log")},
                              not_found=bool(c.get("not_found")))
                for c in raw_commands]
    return TestReport(
        job_id=state.get("job_id", ""),
        migration_type=state.get("migration_type", ""),
        source_stack=state.get("source_stack") or state.get("user_source_stack") or "",
        target_stack=state.get("target_stack") or state.get("user_target_stack") or "",
        model=state.get("model", ""),
        fallback_model=state.get("fallback_model") or "",
        models_used=models_used or ([state["model"]] if state.get("model") else []),
        overall_status=overall_status,
        status_reasons=reasons,
        baseline=BaselineSection(
            available=bool(baseline.get("available")),
            reason=baseline.get("reason", "baseline not executed"),
            totals=TestTotals(**baseline.get("totals", {})) if baseline.get("totals") else TestTotals(),
        ),
        target=TargetSection(
            build_ok=bool(target_run.get("build_ok")),
            totals=totals_of(target_run.get("tests") or []),
        ),
        per_test=per_test,
        generated_tests=state.get("generated_tests") or [],
        commands_executed=commands,
        rejected_commands=[RejectedCommand(**r) for r in state.get("rejected_commands") or []],
        repair_iterations=[RepairIterationRecord(**r) for r in state.get("repair_iterations") or []],
        test_modifications=[TestModification(**m) for m in state.get("test_modifications") or []],
        limitations=list(dict.fromkeys(state.get("limitations") or [])),
        iterations=_iteration_records(state),
        best_iteration=(state.get("best") or {}).get("iteration"),
        token_usage=token_usage,
        missing_tools=missing_tools_of(raw_commands),
        created_at=state.get("created_at", ""),
        started_at=state.get("started_at", ""),
        finished_at=finished_at,
    )


def _cell(value: object) -> str:
    """Text safe inside a Markdown table cell (GFM allows an escaped pipe, even in code spans)."""
    return str(value or "").replace("\n", " ").replace("|", "\\|")


def _md_list(items: list[str], empty: str = "_None._") -> str:
    return "\n".join(f"- {i}" for i in items) if items else empty


def render_test_report_md(report: TestReport) -> str:
    """Human-readable test report."""
    t, b = report.target.totals, report.baseline.totals
    lines = [
        f"# Test & validation report — {report.overall_status}",
        "",
        f"- **Job:** `{report.job_id}`",
        f"- **Migration:** {report.migration_type}",
        f"- **Source stack:** {report.source_stack}",
        f"- **Target stack:** {report.target_stack}",
        f"- **Model:** {report.model}"
        + (f" (fallback: {report.fallback_model})" if report.fallback_model else ""),
        f"- **Models used:** {', '.join(report.models_used) or report.model}",
        f"- **Started / finished:** {report.started_at} / {report.finished_at}",
        "",
        *_missing_tools_md(report),
        "## Why this status",
        _md_list(report.status_reasons),
        "",
        "## Totals",
        "| | total | passed | failed | errors | skipped |",
        "|---|---|---|---|---|---|",
        f"| Baseline ({'available' if report.baseline.available else 'unavailable'}) | {b.total} | {b.passed} | {b.failed} | {b.errors} | {b.skipped} |",
        f"| Target (build {'OK' if report.target.build_ok else 'FAILED'}) | {t.total} | {t.passed} | {t.failed} | {t.errors} | {t.skipped} |",
        "",
    ]
    if not report.baseline.available:
        lines += [f"Baseline unavailable: {report.baseline.reason}", ""]
    lines += ["## Per test", "| test | baseline | target | generated |", "|---|---|---|---|"]
    lines += [f"| `{p.name}` | {p.baseline_result} | {p.target_result} | {'yes' if p.generated else ''} |" for p in report.per_test]
    if not report.per_test:
        lines.append("| _no test results collected_ | | | |")
    lines += ["", "## Commands executed", "| phase | command | exit | seconds | timed out |", "|---|---|---|---|---|"]
    lines += [f"| {c.phase} | `{c.cmd}` | {c.exit_code} | {c.duration_s} | {c.timed_out} |" for c in report.commands_executed]
    lines += ["", "## Rejected commands", _md_list([f"`{r.cmd}` ({r.phase}): {r.reason}" for r in report.rejected_commands])]
    lines += ["", "## Score per iteration",
              "| iter | kind | static | build | passed / total | failed | errors | error groups | tokens | note |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for it in report.iterations:
        mark = " (best)" if it.is_best else ""
        flag = "rolled back" if it.rolled_back else ""
        lines.append(
            f"| {it.iteration}{mark} | {it.kind} | {'ok' if it.static_ok else f'{it.static_issues} issue(s)'} | "
            f"{'ok' if it.build_ok else 'FAILED'} | {it.passed} / {it.total} | {it.failed} | {it.errors} | "
            f"{it.error_groups} | {it.tokens_used} | {flag} {it.note} |"
        )
    if not report.iterations:
        lines.append("| _no build/test iterations ran_ | | | | | | | | | |")
    lines += ["", "## Repair iterations"]
    lines += [_md_list([
        f"#{r.iteration} ({r.kind}): addressed {len(r.failures_addressed)} failure(s); changed {', '.join(r.files_changed) or 'nothing'}"
        + (f"; rejected patches: {'; '.join(r.rejected_patches)}" if r.rejected_patches else "")
        + (" — ROLLED BACK (lowered the score)" if r.rolled_back else "")
        for r in report.repair_iterations
    ])]
    lines += ["", "## Test modifications", _md_list([f"`{m.path}` ({m.phase}): {m.reason}" for m in report.test_modifications])]
    lines += ["", "## Generated tests", _md_list([f"`{g}`" for g in report.generated_tests])]
    lines += ["", "## Limitations", _md_list(report.limitations)]
    u = report.token_usage
    lines += ["", "## Token usage", f"{u.total_tokens} tokens ({u.prompt_tokens} prompt / {u.completion_tokens} completion) in {u.calls} calls; budget {u.budget}.", ""]
    return "\n".join(lines)


def _blueprint_md(bp: dict) -> list[str]:
    out = [bp.get("summary", "") or "_No summary._", ""]
    for key in ("modules", "api_contracts", "data_access", "auth", "config", "integrations"):
        out += [f"**{key.replace('_', ' ').title()}**", _md_list(bp.get(key) or []), ""]
    return out


def render_architecture_md(state: dict) -> str:
    arch = state.get("architecture_result") or {}
    lines = ["# Architecture comparison", "", f"Source stack: {state.get('source_stack', '')}  ", f"Target stack: {state.get('target_stack', '')}", ""]
    if not arch:
        return "\n".join(lines + ["_Architecture analysis did not run._", ""])
    lines += ["## Source blueprint", *_blueprint_md(arch.get("source_blueprint") or {})]
    lines += ["## Target blueprint", *_blueprint_md(arch.get("target_blueprint") or {})]
    lines += ["## Risks", "| severity | risk | mitigation |", "|---|---|---|"]
    lines += [f"| {r.get('severity')} | **{r.get('title')}** — {r.get('description', '')} | {r.get('mitigation', '')} |" for r in arch.get("risks") or []]
    return "\n".join(lines) + "\n"


_STATUS_TEXT = {
    "PASSED": "Passed: every test passed in the migrated project, with real test evidence.",
    "PARTIALLY_VERIFIED": "Partially verified: everything that ran passed, but some evidence is missing.",
    "FAILED": "Failed: the build failed or tests fail in the migrated project.",
}


def render_migration_report_md(state: dict, report: TestReport | None = None) -> str:
    plan = state.get("plan") or {}
    lines = [
        "# Migration report", "",
        f"- **Migration:** {state.get('migration_type', '')}",
        f"- **Source stack:** {state.get('source_stack', '')}",
        f"- **Target stack:** {state.get('target_stack', '')}", "",
    ]
    if report is not None:
        t = report.target.totals
        lines += ["## Result", f"**{_STATUS_TEXT.get(report.overall_status, report.overall_status)}**", ""]
        lines += _missing_tools_md(report)
        lines += [f"- Build: {'succeeded' if report.target.build_ok else 'failed'}",
                  f"- Tests: {t.passed} of {t.total} passed" + (f", {t.failed} failed" if t.failed else "")
                  + (f", {t.errors} errors" if t.errors else "")]
        lines += [f"- {r}" for r in report.status_reasons] + [""]
        lines += render_fix_suggestions_md(report.fix_suggestions)
    arch = state.get("architecture_result") or {}
    if arch:
        lines += ["## Target blueprint summary", (arch.get("target_blueprint") or {}).get("summary", ""), ""]
        lines += ["## Risks", _md_list([f"[{r.get('severity')}] {r.get('title')}: {r.get('mitigation', '')}" for r in arch.get("risks") or []]), ""]
    contract = (plan or {}).get("shared_interfaces") or {}
    if any(contract.values()):
        lines += ["## Shared interfaces contract (binding for every migrated file)",
                  f"Entry point: `{contract.get('entry_point') or '-'}`", "",
                  "| kind | name | file | signature / shape | usage rule |", "|---|---|---|---|---|"]
        lines += [f"| {_cell(i.get('kind'))} | `{_cell(i.get('name'))}` | {_cell(i.get('file'))} | `{_cell(i.get('signature'))}` | "
                  f"{_cell(i.get('usage_rule'))} |" for i in contract.get("items") or []]
        lines += ["", *[f"- {c}" for c in contract.get("conventions") or []], ""]
    if plan:
        lines += ["## Plan", "| id | action | source | target | depends on |", "|---|---|---|---|---|"]
        lines += [f"| {t['id']} | {t['action']} | {t.get('source_path') or ''} | {t.get('target_path') or ''} | {', '.join(t.get('depends_on') or [])} |" for t in plan.get("tasks", [])]
        lines += ["", "### Plan notes", _md_list(plan.get("normalization_notes", []) + plan.get("notes", [])), ""]
        rb = plan.get("target_runbook") or {}
        lines += ["### Target runbook", "```", *[f"[{k}] {c}" for k in ("setup", "build", "static_check", "test") for c in rb.get(k, [])], "```", ""]
    lines += ["## File-by-file changes", "| file | action | status | rationale |", "|---|---|---|---|"]
    for rec in state.get("migration_records") or []:
        rationale = (rec.get("rationale") or rec.get("error") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{rec.get('target_path') or rec.get('source_path')}` | {rec.get('action')} | {rec.get('status')} | {rationale} |")
    for rep in state.get("repair_iterations") or []:
        lines.append(f"| {', '.join(rep.get('files_changed') or []) or '-'} | repair #{rep['iteration']} | applied | {'; '.join(rep.get('notes') or [])} |")
    return "\n".join(lines) + "\n"


def render_dependency_md(state: dict, deterministic: list[dict]) -> str:
    plan = state.get("plan") or {}
    lines = ["# Dependency changes", "", "## Detected from manifests (deterministic)", "| manifest | package | change | from | to |", "|---|---|---|---|---|"]
    lines += [f"| {c['manifest']} | {c['name']} | {c['change']} | {c['from_version']} | {c['to_version']} |" for c in deterministic]
    if not deterministic:
        lines.append("| _no manifest changes detected_ | | | | |")
    lines += ["", "## Planned by the model", "| package | change | from | to | note |", "|---|---|---|---|---|"]
    lines += [f"| {c['name']} | {c['change']} | {c.get('from_version', '')} | {c.get('to_version', '')} | {c.get('note', '')} |" for c in plan.get("dependency_changes", [])]
    return "\n".join(lines) + "\n"


def render_unresolved_md(state: dict, report: TestReport) -> str:
    lines = ["# Unresolved issues", "", f"Overall status: **{report.overall_status}**", "", *_missing_tools_md(report)]
    lines += render_fix_suggestions_md(report.fix_suggestions)
    failing = [p for p in report.per_test if p.target_result in ("failed", "error", "missing")]
    lines += ["## Failing or missing tests", _md_list([f"`{p.name}`: target {p.target_result} (baseline {p.baseline_result})" for p in failing]), ""]
    # Root causes describe the last FAILING iteration; once the final result has no failures they are history.
    still_failing = bool((state.get("target_run") or {}).get("failures")) or report.overall_status == "FAILED"
    causes = (state.get("root_causes") or []) if still_failing else []
    lines += ["## Last root-cause classification", _md_list([f"`{c['test_name']}` — {c['category']}: {c.get('explanation', '')}" for c in causes]), ""]
    failed_tasks = [m for m in state.get("migration_records") or [] if m.get("status") == "failed"]
    lines += ["## Files that could not be migrated", _md_list([f"`{m.get('source_path')}`: {m.get('error', '')}" for m in failed_tasks]), ""]
    if state.get("error"):
        lines += ["## Pipeline error", f"```\n{state['error']}\n```", ""]
    lines += ["## Limitations", _md_list(report.limitations), ""]
    return "\n".join(lines)


MANUAL_GUIDE_NAME = "manual_testing_guide.md"


def fallback_manual_guide(state: dict, report: TestReport) -> ManualTestGuide:
    """The guide from the runbook alone, when the model could not write it."""
    runbook = (state.get("plan") or {}).get("target_runbook") or {}

    def steps(key: str, title: str) -> list[ManualStep]:
        return [ManualStep(title=title, commands=list(runbook.get(key) or []))] if runbook.get(key) else []

    return ManualTestGuide(
        overview=(f"This project was migrated ({state.get('migration_type', '')}) but could not be built or tested on "
                  "the server. Run the steps below on a machine that has the tools installed."),
        prerequisites=[Prerequisite(tool=t) for t in report.missing_tools],
        setup=[ManualStep(title="Unpack the download", explanation="Unzip the migrated project and open a terminal in "
                          "its root folder."), *steps("setup", "Install dependencies")],
        build=steps("build", "Build"),
        automated_tests=steps("test", "Run the tests"),
    )


def _steps_md(steps: list[ManualStep], start: int = 1) -> list[str]:
    lines: list[str] = []
    for n, step in enumerate(steps, start):
        lines.append(f"{n}. **{step.title}**")
        if step.explanation:
            lines += ["", f"   {step.explanation}"]
        if step.commands:
            lines += ["", "   ```sh", *(f"   {c}" for c in step.commands), "   ```"]
        lines.append("")
    return lines


def render_manual_guide_md(guide: ManualTestGuide, state: dict, report: TestReport, *, written_by_model: bool) -> str:
    """The manual testing guide as Markdown, ready to download."""
    title = f"# Manual testing guide: {state.get('migration_type', '') or 'migrated project'}"
    lines = [title, "", f"**{missing_tools_text(report.missing_tools)}**", "",
             f"Target stack: {report.target_stack or state.get('target_stack', '')}  ", f"Run: `{report.job_id}`", ""]
    if guide.overview:
        lines += [guide.overview, ""]
    if guide.prerequisites:
        lines += ["## 1. Prerequisites", "", "| Tool | Version | How to install |", "|---|---|---|"]
        lines += [f"| {_cell(p.tool)} | {_cell(p.version or 'any recent')} | {_cell(p.install)} |" for p in guide.prerequisites]
        lines.append("")
    sections = [("Set up", guide.setup), ("Build", guide.build), ("Run the tests", guide.automated_tests),
                ("Run the application", guide.run_application)]
    number = 2
    for heading, steps in sections:
        if steps:
            lines += [f"## {number}. {heading}", "", *_steps_md(steps)]
            number += 1
    if guide.checks:
        lines += [f"## {number}. Check the behaviour by hand", "", "| # | What | How | Expected |", "|---|---|---|---|"]
        lines += [f"| {i} | {_cell(c.what)} | {_cell(c.how)} | {_cell(c.expected)} |" for i, c in enumerate(guide.checks, 1)]
        lines += ["", "Tick each check off. Anything that differs from *Expected* is a migration defect to report or fix.", ""]
        number += 1
    if guide.troubleshooting:
        lines += [f"## {number}. Troubleshooting", ""]
        lines += [f"- **{t.problem}**: {t.fix}" for t in guide.troubleshooting]
        lines.append("")
    if report.per_test:
        lines += ["## Tests this run expected", "", "These tests exist in the project; on your machine they should pass:", ""]
        lines += [f"- `{p.name}`" for p in report.per_test[:200]]
        lines.append("")
    lines += ["---", "",
              "_Written for this project by StackShift AI from its files, build manifests and runbook. Check commands "
              "before running them._" if written_by_model else
              "_Built from the project's runbook; the model could not write a detailed guide for this run._", ""]
    return "\n".join(lines)


def report_json(report: TestReport) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=2)


# --------------------------------------------------------------------------- how to fix
_CATEGORY_HELP: dict[str, tuple[str, list[str]]] = {
    "migration_defect": (
        "The migrated code is wrong",
        [
            "Open the Diff tab and compare the files listed here with the original.",
            "Correct the code by hand, or start a new run with more repair rounds so the repair step can try again.",
        ],
    ),
    "test_defect": (
        "A generated test is wrong, not the migrated code",
        [
            "Open the generated test file listed here and check what it expects.",
            "Fix or delete that test; your own original tests are the reference for correct behaviour.",
        ],
    ),
    "source_defect": (
        "The original project has the same problem",
        [
            "This test also fails (or cannot run) in the original project, so the migration did not cause it.",
            "Fix it in the original project, or accept it as a known issue.",
        ],
    ),
    "environment": (
        "Something is missing in the environment",
        [
            "Install the missing package, service or tool (for example a database, a system library or an environment variable).",
            "Run the test command locally in the migrated project to confirm, then start a new run.",
        ],
    ),
    "missing_evidence": (
        "The tests did not produce results",
        [
            "Check that the test command in the target runbook (Migration report > Target runbook) is right for this project.",
            "Run it locally in the migrated project; if it needs extra setup, describe that in the technical document.",
        ],
    ),
}


def _model_error_steps(text: str) -> list[str]:
    low = text.lower()
    if any(k in low for k in ("api key", "api_key", "401", "403", "permission", "unauthenticated", "invalid key")):
        return ["Open Settings > Models and check the API key (use Test connection).",
                "Start a new run once the key works."]
    if any(k in low for k in ("429", "quota", "rate limit", "resource_exhausted", "resource exhausted")):
        return ["The model provider's quota or rate limit was reached. Wait for it to reset or raise the quota.",
                "Or configure a secondary model in Settings > Models and enable the fallback, then start a new run."]
    if any(k in low for k in ("timeout", "timed out", "deadline", "unavailable", "503", "500")):
        return ["The model provider did not answer in time. This is usually temporary: start a new run.",
                "If it keeps happening, enable the fallback model in Settings > Models."]
    return ["Start a new run. If the same error comes back, check the model settings in Settings > Models."]


def suggest_fixes(state: dict, report: TestReport) -> list[FixSuggestion]:
    """Problems found in this run and how to solve them, built only from the run's own data."""
    out: list[FixSuggestion] = []
    error = str(state.get("error") or "")
    if error:
        model_problem = any(k in error.lower() for k in ("llm", "model", "gemini", "api", "quota", "429", "token"))
        out.append(FixSuggestion(
            severity="high",
            title="The pipeline stopped early",
            problem=error[:600],
            steps=_model_error_steps(error) if model_problem else [
                "The results are partial: everything produced before the error is in the ZIP.",
                "Read the error above; if it names a file or command, check that first, then start a new run.",
            ],
        ))

    if report.missing_tools:
        out.append(FixSuggestion(
            severity="high",
            title=missing_tools_title(report.missing_tools),
            problem=missing_tools_text(report.missing_tools),
            steps=[
                "Download the migrated project (Download migrated project) and test it manually on a machine "
                f"that has {' and '.join(report.missing_tools)} installed.",
                "Or install it where the backend runs, restart the backend and start a new run, so the tests run here.",
            ],
        ))

    target_run = state.get("target_run") or {}
    if target_run and not report.target.build_ok and not (target_run.get("failed_step") or {}).get("not_found"):
        step = target_run.get("failed_step") or {}
        failed_cmd = next((c for c in reversed(report.commands_executed) if c.exit_code not in (0, None) or c.timed_out), None)
        cmd = step.get("cmd") or (failed_cmd.cmd if failed_cmd else "")
        log = failed_cmd.log if failed_cmd and failed_cmd.log else ""
        out.append(FixSuggestion(
            severity="high",
            title="The migrated project does not build",
            problem=f"`{cmd}` failed (exit {step.get('exit_code', failed_cmd.exit_code if failed_cmd else '?')})"
                    + (" — it timed out" if failed_cmd and failed_cmd.timed_out else "") if cmd else "A setup or build step failed.",
            steps=[
                *([f"Read the log `reports/logs/{log}` in the downloaded ZIP to see the exact error."] if log else []),
                "Most build failures are a missing or wrong dependency version: check Dependencies and the requirements/manifest file.",
                f"Run `{cmd}` yourself in the migrated project, fix what it reports, then run the tests." if cmd
                else "Run the setup and build commands yourself in the migrated project and fix what they report.",
            ],
        ))

    still_failing = bool(target_run.get("failures")) or report.overall_status == "FAILED"
    causes = (state.get("root_causes") or []) if still_failing else []
    by_category: dict[str, list[dict]] = {}
    for c in causes:
        by_category.setdefault(c.get("category", ""), []).append(c)
    for category, items in by_category.items():
        title, steps = _CATEGORY_HELP.get(category, ("Unclassified failures", ["Run the failing tests locally and read the error."]))
        files = sorted({f for c in items for f in c.get("suspected_files") or []})
        explanations = [f"`{c.get('test_name')}`: {c.get('explanation')}" for c in items if c.get("explanation")]
        out.append(FixSuggestion(
            severity="high" if category in ("migration_defect", "environment") else "medium",
            title=f"{title} ({len(items)} failing test{'s' if len(items) != 1 else ''})",
            problem="; ".join(explanations)[:1500] or ", ".join(f"`{c.get('test_name')}`" for c in items[:10]),
            steps=steps,
            files=files[:20],
        ))
    classified = {c.get("test_name") for c in causes}
    unexplained = [p for p in report.per_test if p.target_result in ("failed", "error") and p.name not in classified]
    if unexplained:
        out.append(FixSuggestion(
            severity="high",
            title=f"{len(unexplained)} test{'s' if len(unexplained) != 1 else ''} still fail{'s' if len(unexplained) == 1 else ''}",
            problem=", ".join(f"`{p.name}`" for p in unexplained[:10]) + (" …" if len(unexplained) > 10 else ""),
            steps=["Run these tests locally in the migrated project and read the error.",
                   "Compare the code they test with the original in the Diff tab.",
                   "Or start a new run with more repair rounds."],
        ))
    missing = [p for p in report.per_test if p.target_result == "missing"]
    if missing:
        out.append(FixSuggestion(
            severity="high",
            title=f"{len(missing)} original test{'s are' if len(missing) != 1 else ' is'} missing after migration",
            problem=", ".join(f"`{p.name}`" for p in missing[:10]),
            steps=["These tests passed or ran in the original project but were not found in the migrated one.",
                   "Check whether the test files were renamed or removed, and restore them."],
        ))

    failed_files = [m for m in state.get("migration_records") or [] if m.get("status") == "failed"]
    if failed_files:
        out.append(FixSuggestion(
            severity="high",
            title=f"{len(failed_files)} file{'s' if len(failed_files) != 1 else ''} could not be migrated",
            problem="; ".join(f"`{m.get('source_path')}`: {m.get('error', '')}" for m in failed_files[:5])[:1500],
            steps=["These files were copied over unchanged, so they still use the old stack.",
                   "Start a new run (the usual cause is a temporary model error), or migrate them by hand."],
            files=[m.get("target_path") or m.get("source_path") or "" for m in failed_files[:20]],
        ))

    if report.rejected_commands:
        out.append(FixSuggestion(
            severity="medium",
            title="Some commands were not allowed to run",
            problem="; ".join(f"`{r.cmd}`: {r.reason}" for r in report.rejected_commands[:5]),
            steps=["For safety only known build and test tools are run.",
                   "Run these commands yourself in the migrated project if they are needed."],
        ))

    for text in report.limitations:
        low = text.lower()
        if "repair budget exhausted" in low:
            out.append(FixSuggestion(severity="medium", title="Repair ran out of rounds", problem=text,
                                     steps=["Start a new run with more repair rounds (Run again > Repair rounds)."]))
        elif "token budget" in low:
            out.append(FixSuggestion(severity="medium", title="The token budget ran out", problem=text,
                                     steps=["Raise MIG_TOKEN_BUDGET in the backend .env, or migrate a smaller project, then start a new run."]))
        elif "time budget" in low:
            out.append(FixSuggestion(severity="medium", title="The run ran out of time", problem=text,
                                     steps=["Raise MIG_JOB_TIME_BUDGET_S in the backend .env, then start a new run."]))
        elif low.startswith("baseline unavailable") and not report.missing_tools:
            out.append(FixSuggestion(severity="medium", title="The original tests could not run", problem=text,
                                     steps=["Without a baseline the result cannot be compared with the original behaviour.",
                                            "Make sure the original project includes its dependency file and that its tests run with a standard command."]))
        elif "no technical document" in low or "no extractable text" in low:
            out.append(FixSuggestion(severity="low", title="No usable technical document", problem=text,
                                     steps=["Add a text-based PDF that describes the target stack and conventions; it guides architecture, planning and migration."]))
        elif "were modified by repair" in low:
            out.append(FixSuggestion(severity="low", title="Files meant to stay unchanged were changed", problem=text,
                                     steps=["Review those files in the Diff tab against the original."]))
    return out


def render_fix_suggestions_md(suggestions: list[FixSuggestion]) -> list[str]:
    if not suggestions:
        return ["## How to fix", "No problems were found that need action.", ""]
    lines = ["## How to fix", ""]
    for i, s in enumerate(suggestions, 1):
        lines += [f"### {i}. {s.title} ({s.severity} priority)", ""]
        if s.problem:
            lines += [f"**Problem:** {s.problem}", ""]
        if s.files:
            lines += ["**Files:** " + ", ".join(f"`{f}`" for f in s.files), ""]
        lines += [f"{n}. {step}" for n, step in enumerate(s.steps, 1)] + [""]
    return lines
