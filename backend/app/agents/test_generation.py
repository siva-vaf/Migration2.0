"""Test-generation agent: writes target tests from source behaviour when tests are scarce."""

from __future__ import annotations

from app.agents.common import render, system_prompt, truncate, untrusted
from app.llm.base import LLMClient
from app.schemas import TestGenerationResult


def generate_tests(
    llm: LLMClient,
    *,
    migration_type: str,
    source_stack: str,
    target_stack: str,
    test_commands: list[str],
    existing_tests: list[str],
    source_outlines: dict[str, str],
    target_outlines: dict[str, str],
) -> TestGenerationResult:
    """Generate new test files for the target. All returned files are marked ``generated``."""
    src = "\n\n".join(untrusted(f"source:{p}", truncate(o, 4000)) for p, o in source_outlines.items())
    tgt = "\n\n".join(untrusted(f"target:{p}", truncate(o, 4000)) for p, o in target_outlines.items())
    prompt = render(
        "test_generation",
        migration_type=migration_type,
        source_stack=source_stack,
        target_stack=target_stack,
        test_commands=", ".join(test_commands) or "(none)",
        existing_tests=", ".join(existing_tests) or "(none)",
        source_outlines=truncate(src, 40_000) or "(none)",
        target_outlines=truncate(tgt, 40_000) or "(none)",
    )
    return llm.generate_json(agent="test_generation", system=system_prompt(), prompt=prompt, schema=TestGenerationResult)
