"""The shared contract reaches every migration/repair/re-migration prompt; repair sees grouped failures."""

from __future__ import annotations

from app.agents.migration import MigrationContext, migrate_file
from app.agents.remigration import batch_by_size, remigrate_files
from app.agents.repair import propose_repair
from app.llm.fake import FakeLLMClient
from app.schemas import FailureClassification, PlanResult, PlanTask, Runbook, SharedContract
from tests.fake_responses import CONTRACT


def _capture(agent: str, response: dict) -> tuple[FakeLLMClient, list[str]]:
    prompts: list[str] = []

    def handler(prompt: str, meta: dict) -> dict:
        prompts.append(prompt)
        return response

    return FakeLLMClient({agent: handler}), prompts


def test_plan_schema_carries_contract_and_empty_detection() -> None:
    plan = PlanResult(tasks=[], target_runbook=Runbook(), shared_interfaces=CONTRACT)
    assert plan.shared_interfaces.entry_point == "app:create_app"
    assert {i.kind for i in plan.shared_interfaces.items} == {"function", "class", "route"}
    assert SharedContract().is_empty() and not plan.shared_interfaces.is_empty()
    assert PlanResult(tasks=[], target_runbook=Runbook()).shared_interfaces.is_empty()


def test_migration_prompt_contains_binding_contract() -> None:
    llm, prompts = _capture("migration", {"content": "x = 1\n", "rationale": "r"})
    ctx = MigrationContext("Flask to FastAPI", "Flask", "FastAPI", {"summary": "s"}, contract=CONTRACT)
    migrate_file(llm, task=PlanTask(id="t1", action="migrate", source_path="a.py", target_path="a.py"),
                 context=ctx, source_content="x = 1\n", dependency_outlines={}, doc_excerpts=[], max_chars=10_000)
    assert "BINDING SHARED CONTRACT" in prompts[0]
    assert "app:create_app" in prompts[0] and "DELETE /items/{item_id}" in prompts[0]


def test_repair_prompt_groups_and_contract_and_whole_project_meta() -> None:
    llm, prompts = _capture("repair", {"patches": [
        {"path": "app/__init__.py", "content": "a", "rationale": ""},
        {"path": "app/auth.py", "content": "b", "rationale": ""},
    ]})
    group = {"name": "G1: TypeError: 'Config' object is not subscriptable (20 test(s))",
             "message": "TypeError: 'Config' object is not subscriptable", "tests": [f"t{i}" for i in range(20)], "count": 20}
    result = propose_repair(
        llm, migration_type="m", source_stack="s", target_stack="t", iteration=1,
        items=[FailureClassification(test_name=group["name"], category="migration_defect")], groups=[group],
        contract=CONTRACT, target_files={"app/__init__.py": "x", "app/auth.py": "y", "app/config.py": "z"},
        source_files={}, log_tail="", previous=[], whole_project=True,
    )
    assert len(result.patches) == 2  # one response may change several files
    prompt = prompts[0]
    assert "WHOLE target project" in prompt and "BINDING SHARED CONTRACT" in prompt
    assert prompt.count("not subscriptable") >= 1 and '"affected_test_count": 20' in prompt
    assert llm.calls[0]["meta"]["whole_project"] is True
    assert llm.calls[0]["meta"]["files"] == ["app/__init__.py", "app/auth.py", "app/config.py"]


def test_remigration_prompt_and_batching() -> None:
    llm, prompts = _capture("remigration", {"patches": [{"path": "app.py", "content": "ok", "rationale": ""}]})
    remigrate_files(llm, migration_type="m", source_stack="s", target_stack="t", contract=CONTRACT, blueprint={},
                    files=[{"target_path": "app.py", "source_path": "app.py", "source": "flask", "current": "broken"}],
                    groups=[], reason="the pass count did not improve over the last 2 iterations")
    assert "BINDING SHARED CONTRACT" in prompts[0] and "did not improve" in prompts[0]
    items = [{"source": "a" * 40, "current": "b" * 40}] * 5
    assert [len(b) for b in batch_by_size(items, 200)] == [2, 2, 1]
