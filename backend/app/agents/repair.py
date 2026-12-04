"""Repair agent: scoped patches to target files plus deterministic test-integrity checks."""

from __future__ import annotations

import re

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import FailureClassification, RepairResult

_ASSERT_RE = re.compile(
    r"\bassert\b|\bself\.assert\w*\(|\bassert[A-Z]\w*\(|\bexpect\(|\.should\b|\bAssert\.\w+\(|\brequire\.\w+\(|\bt\.(Error|Fatal)f?\("
)
_TEST_CASE_RE = re.compile(r"^\s*(?:async\s+)?def\s+test\w*|@Test\b|\bit\(|\btest\(|^func\s+Test\w*|#\[test\]|\[Fact\]|\[Test\]", re.MULTILINE)
_SKIP_RE = re.compile(
    r"pytest\.mark\.skip|pytest\.skip\(|pytest\.mark\.xfail|unittest\.skip|@Disabled|@Ignore|\bxit\(|\bxdescribe\(|\.skip\(|\bt\.Skip|#\[ignore\]|Skip\s*="
)


def check_test_patch(old: str, new: str) -> tuple[bool, str]:
    """Reject test-file changes that delete tests, weaken assertions or add skips."""
    old_cases, new_cases = len(_TEST_CASE_RE.findall(old)), len(_TEST_CASE_RE.findall(new))
    if new_cases < old_cases:
        return False, f"would remove test cases ({old_cases} -> {new_cases})"
    old_asserts, new_asserts = len(_ASSERT_RE.findall(old)), len(_ASSERT_RE.findall(new))
    if new_asserts < old_asserts:
        return False, f"would remove assertions ({old_asserts} -> {new_asserts})"
    if len(_SKIP_RE.findall(new)) > len(_SKIP_RE.findall(old)):
        return False, "would add skip/xfail markers"
    return True, ""


def propose_repair(
    llm: LLMClient,
    *,
    migration_type: str,
    source_stack: str,
    target_stack: str,
    iteration: int,
    items: list[FailureClassification],
    groups: list[dict],
    contract: dict,
    target_files: dict[str, str],
    source_files: dict[str, str],
    log_tail: str,
    previous: list[dict],
    whole_project: bool,
    protected_files: list[str] | tuple[str, ...] = (),
    protected_editable: bool = False,
) -> RepairResult:
    """Ask the model for full-content patches (possibly several files) that fix ``migration_defect``
    groups and correct generated tests classified as ``test_defect``.

    ``protected_files`` were planned ``copy_unchanged``; unless ``protected_editable`` (an original
    test, the build or the static check points at them) patches to them are rejected by the caller,
    and the prompt says so up front.

    ``groups`` are failures grouped by error message (one entry per root cause, with the
    affected test names), so the model fixes each cause once instead of per test.
    """
    by_name = {g["name"]: g for g in groups}
    failures = []
    for item in items:
        group = by_name.get(item.test_name, {})
        failures.append({
            "error": item.test_name, "category": item.category, "explanation": item.explanation,
            "suspected_files": item.suspected_files,
            "message": truncate(group.get("message", ""), 2000), "affected_tests": (group.get("tests") or [])[:25],
            "affected_test_count": group.get("count", 1),
        })
    scope = ("You are given the WHOLE target project. Fix every root cause consistently across ALL files that need it, "
             "in ONE response (several patches are expected when an interface is used in several files)."
             if whole_project else
             "You are given the files most likely involved. You may patch several of them in one response.")
    prompt = render(
        "repair",
        migration_type=migration_type,
        source_stack=source_stack,
        target_stack=target_stack,
        iteration=iteration,
        scope=scope,
        protected=_protected_note(protected_files, protected_editable),
        contract=to_json(contract, limit=12_000) if contract else "(none)",
        failures=to_json(failures, limit=30_000),
        previous=to_json(previous, limit=8000) if previous else "(none)",
        target_files="\n\n".join(untrusted(f"target:{p}", truncate(c, 40_000)) for p, c in target_files.items()) or "(none)",
        source_files="\n\n".join(untrusted(f"source:{p}", truncate(c, 20_000)) for p, c in source_files.items()) or "(none)",
        log_tail=untrusted("command_output", log_tail),
    )
    return llm.generate_json(agent="repair", system=system_prompt(), prompt=prompt, schema=RepairResult,
                             meta={"iteration": iteration, "files": sorted(target_files), "whole_project": whole_project,
                                   "groups": len(failures)})


def _protected_note(protected_files, editable: bool) -> str:
    if not protected_files:
        return "(none)"
    files = ", ".join(sorted(protected_files))
    if editable:
        return (f"{files}. The plan keeps these files unchanged; change them only if a failing ORIGINAL test, "
                "the build or the static check cannot be fixed elsewhere.")
    return (f"{files}. The plan keeps these files unchanged and only generated tests are failing, so patches to "
            "them WILL BE REJECTED. Fix other files, or correct the generated test (test_defect).")
