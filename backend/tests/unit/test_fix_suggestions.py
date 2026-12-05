"""Fix suggestions are built only from the run's own data."""

from app.reporting import render_fix_suggestions_md, render_unresolved_md, suggest_fixes
from app.schemas import BaselineSection, CommandRecord, PerTestEntry, TargetSection, TestReport


def _report(**kw) -> TestReport:
    base = dict(job_id="j", migration_type="m", source_stack="s", target_stack="t", model="x",
                overall_status="FAILED", baseline=BaselineSection(available=True), target=TargetSection(build_ok=True))
    return TestReport(**{**base, **kw})


def test_passed_run_has_no_suggestions():
    report = _report(overall_status="PASSED")
    assert suggest_fixes({}, report) == []
    assert "No problems were found" in "\n".join(render_fix_suggestions_md([]))


def test_build_failure_points_at_command_and_log():
    report = _report(
        target=TargetSection(build_ok=False),
        commands_executed=[CommandRecord(cmd="pip install -r requirements.txt", exit_code=1, duration_s=2.0, log="setup_1.log")],
    )
    state = {"target_run": {"build_ok": False, "failed_step": {"cmd": "pip install -r requirements.txt", "exit_code": 1}}}
    [s] = suggest_fixes(state, report)
    assert s.severity == "high" and "does not build" in s.title
    assert "pip install -r requirements.txt" in s.problem
    assert any("reports/logs/setup_1.log" in step for step in s.steps)


def test_root_causes_grouped_by_category_with_files():
    report = _report(per_test=[PerTestEntry(name="t::a", baseline_result="passed", target_result="failed")])
    state = {
        "target_run": {"build_ok": True, "failures": [{"name": "t::a"}]},
        "root_causes": [{"test_name": "t::a", "category": "migration_defect", "explanation": "wrong route",
                         "suspected_files": ["app.py"]}],
    }
    [s] = suggest_fixes(state, report)
    assert "migrated code is wrong" in s.title and s.files == ["app.py"] and "wrong route" in s.problem


def test_model_errors_and_limitations():
    report = _report(limitations=["Repair budget exhausted after 3 iteration(s) with 2 failure(s) remaining."])
    titles = [s.title for s in suggest_fixes({"error": "migration failed: LLMError: 429 quota exceeded"}, report)]
    assert titles == ["The pipeline stopped early", "Repair ran out of rounds"]
    first = suggest_fixes({"error": "LLMError: 429 quota exceeded"}, report)[0]
    assert any("fallback" in step for step in first.steps)


def test_unresolved_report_starts_with_how_to_fix():
    report = _report(per_test=[PerTestEntry(name="t::b", baseline_result="passed", target_result="missing")])
    report.fix_suggestions = suggest_fixes({}, report)
    md = render_unresolved_md({}, report)
    assert md.index("## How to fix") < md.index("## Failing or missing tests")
    assert "missing after migration" in md


def test_missing_tool_tells_the_user_to_test_manually():
    from app.reporting import build_test_report, render_migration_report_md, render_test_report_md
    from app.schemas import TokenUsageReport

    state = {
        "baseline_run": {"available": False, "reason": "Required executable not found for `mvn -q -B test`."},
        "target_run": {"build_ok": False, "failed_step": {"cmd": "mvn -q -B test", "exit_code": None, "not_found": True}},
        "commands_executed": [
            {"cmd": "mvn -q -B test", "exit_code": None, "duration_s": 0.0, "phase": "baseline", "timed_out": False, "log": "", "not_found": True},
            {"cmd": "mvn -q -B test", "exit_code": None, "duration_s": 0.0, "phase": "target", "timed_out": False, "log": "", "not_found": True},
        ],
        "limitations": ["baseline unavailable: Required executable not found for `mvn -q -B test`."],
    }
    report = build_test_report(state, overall_status="FAILED", reasons=[], token_usage=TokenUsageReport(), finished_at="")
    assert report.missing_tools == ["Maven"]
    assert report.commands_executed[0].not_found

    [s] = suggest_fixes(state, report)  # not also "does not build" / "original tests could not run"
    assert s.severity == "high" and s.title == "Maven is not available on the server"
    assert "test it manually" in s.problem

    notice = "> **Maven is not available on the server, so this code could not be tested here. " \
             "Download the code to your machine and test it manually.**"
    for md in (render_test_report_md(report), render_migration_report_md(state, report), render_unresolved_md(state, report)):
        assert notice in md
