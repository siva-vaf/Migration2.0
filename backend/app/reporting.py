"""Report construction: per-test comparison, test_report.json and the Markdown reports."""

from __future__ import annotations

import json
from pathlib import PurePosixPath

from app.schemas import (
    BaselineSection,
    CommandRecord,
    IterationRecord,
    PerTestEntry,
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


def _iteration_records(state: dict) -> list[IterationRecord]:
    best = (state.get("best") or {}).get("iteration")
    return [IterationRecord(**{**it, "is_best": it["iteration"] == best}) for it in state.get("iterations") or []]


def build_test_report(state: dict, *, overall_status: str, reasons: list[str], token_usage: TokenUsageReport,
                      finished_at: str, models_used: list[str] | None = None) -> TestReport:
    """Assemble the machine-readable report from the final graph state."""
    baseline = state.get("baseline_run") or {}
    target_run = state.get("target_run") or {}
    per_test = [PerTestEntry(**p) for p in state.get("per_test") or []]
    commands = [CommandRecord(**{k: c.get(k) for k in ("cmd", "exit_code", "duration_s", "phase", "timed_out", "log")})
                for c in state.get("commands_executed") or []]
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
        created_at=state.get("created_at", ""),
        started_at=state.get("started_at", ""),
        finished_at=finished_at,
    )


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


def render_migration_report_md(state: dict) -> str:
    plan = state.get("plan") or {}
    lines = [
        "# Migration report", "",
        f"- **Migration:** {state.get('migration_type', '')}",
        f"- **Source stack:** {state.get('source_stack', '')}",
        f"- **Target stack:** {state.get('target_stack', '')}", "",
    ]
    arch = state.get("architecture_result") or {}
    if arch:
        lines += ["## Target blueprint summary", (arch.get("target_blueprint") or {}).get("summary", ""), ""]
        lines += ["## Risks", _md_list([f"[{r.get('severity')}] {r.get('title')}: {r.get('mitigation', '')}" for r in arch.get("risks") or []]), ""]
    contract = (plan or {}).get("shared_interfaces") or {}
    if any(contract.values()):
        lines += ["## Shared interfaces contract (binding for every migrated file)",
                  f"Entry point: `{contract.get('entry_point') or '-'}`", "",
                  "| kind | name | file | signature / shape | usage rule |", "|---|---|---|---|---|"]
        lines += [f"| {i.get('kind')} | `{i.get('name')}` | {i.get('file', '')} | `{i.get('signature', '')}` | "
                  f"{(i.get('usage_rule') or '').replace('|', '/')} |" for i in contract.get("items") or []]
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
    lines = ["# Unresolved issues", "", f"Overall status: **{report.overall_status}**", ""]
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


def report_json(report: TestReport) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=2)
