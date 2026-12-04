"""Deterministic quality gate. Decides PASSED / PARTIALLY_VERIFIED / FAILED from tool evidence only.

* PASSED: build OK and every test passes with execution evidence (JUnit results),
  a baseline exists, at least one non-generated test ran, nothing was skipped or rejected.
* PARTIALLY_VERIFIED: available checks pass but evidence is missing or incomplete.
* FAILED: build/setup fails, or any test fails/errors/is missing in the target where it
  did not already fail in the baseline.

The LLM never influences this decision.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.schemas import OverallStatus, PerTestEntry

FAILING = frozenset({"failed", "error", "missing"})
BASELINE_FAILING = frozenset({"failed", "error"})


@dataclass
class GateInput:
    build_ok: bool
    tests_executed: bool
    junit_evidence: bool
    test_commands_ok: bool
    baseline_available: bool
    per_test: list[PerTestEntry]
    rejected_commands: int = 0
    incomplete_commands: int = 0  # not found / timed out / skipped
    extra_failures: list[str] = field(default_factory=list)  # e.g. test command crashed without results


@dataclass
class GateResult:
    status: OverallStatus
    reasons: list[str]


def evaluate(gate: GateInput) -> GateResult:
    """Apply the gate rules and explain the decision."""
    failed: list[str] = []
    partial: list[str] = []

    if not gate.build_ok:
        failed.append("Target setup/build failed.")
    regressions = [t for t in gate.per_test if t.target_result in FAILING and t.baseline_result not in BASELINE_FAILING]
    if regressions:
        names = ", ".join(t.name for t in regressions[:10])
        failed.append(f"{len(regressions)} test(s) fail, error or are missing in the target: {names}")
    failed.extend(gate.extra_failures)

    preexisting = [t for t in gate.per_test if t.target_result in BASELINE_FAILING and t.baseline_result in BASELINE_FAILING]
    if preexisting:
        partial.append(f"{len(preexisting)} test(s) fail in both baseline and target (pre-existing source defects).")
    executed = [t for t in gate.per_test if t.target_result in ("passed", "failed", "error")]
    if not gate.tests_executed or not gate.junit_evidence or not executed:
        partial.append("No per-test execution evidence for the target (no test results were collected).")
    if not gate.test_commands_ok and not failed:
        partial.append("A test command exited non-zero although no individual test failure was recorded.")
    if not gate.baseline_available:
        partial.append("No baseline: the original project could not be executed, so behaviour equivalence is unverified.")
    if executed and all(t.generated for t in executed):
        partial.append("Only generated tests were executed; no original tests verify the target.")
    weakened = [t for t in gate.per_test if t.target_result == "skipped" and t.baseline_result == "passed"]
    if weakened:
        partial.append(f"{len(weakened)} test(s) passed in baseline but were skipped in target.")
    if gate.rejected_commands:
        partial.append(f"{gate.rejected_commands} command(s) were rejected by the execution policy.")
    if gate.incomplete_commands:
        partial.append(f"{gate.incomplete_commands} command(s) did not complete (missing tool or timeout).")

    if failed:
        return GateResult("FAILED", failed + partial)
    if partial:
        return GateResult("PARTIALLY_VERIFIED", partial)
    return GateResult("PASSED", ["Build succeeded and all tests passed with execution evidence; baseline comparison available."])
