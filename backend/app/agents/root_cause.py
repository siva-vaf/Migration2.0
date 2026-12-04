"""Root-cause agent: classifies failures. Baseline evidence overrides the model."""

from __future__ import annotations

from app.agents.common import render, system_prompt, to_json, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import FailureClassification, RootCauseResult

BASELINE_FAILED = frozenset({"failed", "error"})


def classify_failures(
    llm: LLMClient,
    *,
    migration_type: str,
    source_stack: str,
    target_stack: str,
    failures: list[dict],
    target_files: list[str],
    log_tail: str,
    generated_context: str = "",
) -> list[FailureClassification]:
    """Classify each failure dict ``{name, outcome, message, baseline_result, generated_only}``.

    * Failures that also failed in the baseline are ``source_defect`` deterministically.
    * The model classifies the rest; its output is validated and unknown test names ignored.
    * ``test_defect`` (the test is wrong, the code is right) is accepted only for failures whose
      tests are ALL generated (``generated_only``); original tests are authoritative, so the model
      can never blame them.
    * Anything the model leaves out defaults to ``migration_defect`` (so it is repaired and
      can never silently pass).

    ``generated_context`` (generated test files and original source, already delimited as
    untrusted data) lets the model judge generated tests against the original behaviour.
    """
    decided: dict[str, FailureClassification] = {}
    ask: list[dict] = []
    for failure in failures:
        if failure.get("category"):  # deterministic (e.g. static-check issues): no model call
            decided[failure["name"]] = FailureClassification(
                test_name=failure["name"], category=failure["category"],
                explanation=(failure.get("message") or "")[:500], suspected_files=list(failure.get("files") or []),
            )
        elif failure.get("baseline_result") in BASELINE_FAILED:
            decided[failure["name"]] = FailureClassification(
                test_name=failure["name"], category="source_defect",
                explanation="Also fails in the baseline (original project).",
            )
        else:
            ask.append(failure)
    if ask:
        prompt = render(
            "root_cause",
            migration_type=migration_type,
            source_stack=source_stack,
            target_stack=target_stack,
            failures=to_json([{**f, "message": truncate(f.get("message", ""), 1500), "tests": (f.get("tests") or [])[:20]}
                              for f in ask], limit=30_000),
            target_files=", ".join(target_files[:500]),
            log_tail=untrusted("command_output", log_tail),
            generated_context=generated_context or "(no failing generated tests)",
        )
        result = llm.generate_json(agent="root_cause", system=system_prompt(), prompt=prompt, schema=RootCauseResult)
        names = {f["name"] for f in ask}
        generated_only = {f["name"] for f in ask if f.get("generated_only")}
        known_files = set(target_files)
        for item in result.items:
            if item.test_name in names and item.test_name not in decided:
                if item.category == "source_defect":  # the model cannot claim this without baseline evidence
                    item = item.model_copy(update={"category": "missing_evidence",
                                                   "explanation": f"{item.explanation} (model said source_defect, but the baseline does not show this failure)"})
                elif item.category == "test_defect" and item.test_name not in generated_only:
                    # only generated tests can be wrong; original tests define the expected behaviour
                    item = item.model_copy(update={"category": "migration_defect",
                                                   "explanation": f"{item.explanation} (model said test_defect, but original tests are authoritative)"})
                decided[item.test_name] = item.model_copy(
                    update={"suspected_files": [p for p in item.suspected_files if p in known_files]}
                )
        for failure in ask:
            decided.setdefault(failure["name"], FailureClassification(
                test_name=failure["name"], category="migration_defect",
                explanation="Not classified by the model; treated as a migration defect.",
            ))
    return [decided[f["name"]] for f in failures]
