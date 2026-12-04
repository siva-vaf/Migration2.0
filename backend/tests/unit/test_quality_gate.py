"""Quality-gate decision table: PASSED only with full evidence."""

from __future__ import annotations

from app.quality_gate import GateInput, evaluate
from app.schemas import PerTestEntry


def t(name: str, base: str, target: str, generated: bool = False) -> PerTestEntry:
    return PerTestEntry(name=name, baseline_result=base, target_result=target, generated=generated)


def gate(**overrides) -> GateInput:
    defaults = dict(
        build_ok=True, tests_executed=True, junit_evidence=True, test_commands_ok=True, baseline_available=True,
        per_test=[t("a", "passed", "passed"), t("b", "passed", "passed")],
    )
    defaults.update(overrides)
    return GateInput(**defaults)


def test_passed_with_full_evidence() -> None:
    assert evaluate(gate()).status == "PASSED"


def test_build_failure_is_failed() -> None:
    assert evaluate(gate(build_ok=False)).status == "FAILED"


def test_regression_is_failed() -> None:
    assert evaluate(gate(per_test=[t("a", "passed", "failed"), t("b", "passed", "passed")])).status == "FAILED"


def test_missing_test_in_target_is_failed() -> None:
    assert evaluate(gate(per_test=[t("a", "passed", "missing"), t("b", "passed", "passed")])).status == "FAILED"


def test_failing_generated_test_is_failed() -> None:
    per = [t("a", "passed", "passed"), t("g", "not_run", "failed", generated=True)]
    assert evaluate(gate(per_test=per)).status == "FAILED"


def test_no_baseline_is_partial() -> None:
    per = [t("a", "not_run", "passed")]
    result = evaluate(gate(baseline_available=False, per_test=per))
    assert result.status == "PARTIALLY_VERIFIED"
    assert any("baseline" in r.lower() for r in result.reasons)


def test_no_tests_executed_is_never_passed() -> None:
    assert evaluate(gate(per_test=[], tests_executed=False, junit_evidence=False)).status == "PARTIALLY_VERIFIED"
    assert evaluate(gate(per_test=[], junit_evidence=False)).status == "PARTIALLY_VERIFIED"


def test_generated_only_is_partial() -> None:
    per = [t("g1", "not_run", "passed", generated=True)]
    assert evaluate(gate(per_test=per)).status == "PARTIALLY_VERIFIED"


def test_preexisting_failure_is_partial() -> None:
    per = [t("a", "failed", "failed"), t("b", "passed", "passed")]
    assert evaluate(gate(per_test=per)).status == "PARTIALLY_VERIFIED"


def test_rejected_or_incomplete_commands_are_partial() -> None:
    assert evaluate(gate(rejected_commands=1)).status == "PARTIALLY_VERIFIED"
    assert evaluate(gate(incomplete_commands=1)).status == "PARTIALLY_VERIFIED"


def test_skipped_in_target_but_passed_in_baseline_is_partial() -> None:
    per = [t("a", "passed", "skipped"), t("b", "passed", "passed")]
    assert evaluate(gate(per_test=per)).status == "PARTIALLY_VERIFIED"
