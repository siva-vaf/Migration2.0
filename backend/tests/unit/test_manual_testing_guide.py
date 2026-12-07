"""The manual testing guide written when a tool the migrated project needs is missing on the server."""

from __future__ import annotations

from pathlib import Path

from app.agents.manual_testing import build_manual_guide
from app.llm.fake import FakeLLMClient
from app.reporting import build_test_report, fallback_manual_guide, render_manual_guide_md
from app.schemas import ManualCheck, ManualStep, ManualTestGuide, Prerequisite, TokenUsageReport

STATE = {
    "migration_type": "Java 8 to Java 21",
    "target_stack": "Java 21 / Spring Boot 3",
    "plan": {"target_runbook": {"setup": [], "build": ["mvn -q -B compile"], "test": ["mvn -q -B test"]}},
    "target_files": ["pom.xml", "src/main/java/shop/App.java", "src/test/java/shop/AppTest.java"],
    "commands_executed": [{"cmd": "mvn -q -B test", "exit_code": None, "duration_s": 0.0, "phase": "target",
                           "timed_out": False, "log": "", "not_found": True}],
    "doc_digest": "Use Java 21 records for DTOs.",
}


def _report():
    return build_test_report(STATE, overall_status="FAILED", reasons=[], token_usage=TokenUsageReport(), finished_at="")


def test_the_model_writes_the_guide_from_the_projects_own_files(tmp_path: Path) -> None:
    (tmp_path / "pom.xml").write_text("<project><artifactId>shop</artifactId><java.version>21</java.version></project>")
    guide = ManualTestGuide(
        overview="A Spring Boot shop service.",
        prerequisites=[Prerequisite(tool="Java (JDK)", version="21", install="https://adoptium.net")],
        build=[ManualStep(title="Compile", commands=["mvn -q -B compile"], explanation="Ends with BUILD SUCCESS.")],
        automated_tests=[ManualStep(title="Run the tests", commands=["mvn -q -B test"])],
        checks=[ManualCheck(what="List products", how="GET http://localhost:8080/products", expected="200 and a JSON list")],
    )
    prompts: list[str] = []
    llm = FakeLLMClient({"manual_testing": lambda prompt, _meta: prompts.append(prompt) or guide})
    report = _report()
    assert report.missing_tools == ["Maven"]
    built = build_manual_guide(llm, STATE, tmp_path, report.missing_tools)
    [prompt] = prompts
    assert "<java.version>21</java.version>" in prompt and "src/test/java/shop/AppTest.java" in prompt
    assert "Maven" in prompt and "Use Java 21 records" in prompt and "mvn -q -B test" in prompt

    md = render_manual_guide_md(built, STATE, report, written_by_model=True)
    assert md.startswith("# Manual testing guide: Java 8 to Java 21")
    assert "**Maven is not available on the server, so this code could not be tested here." in md
    assert "| Java (JDK) | 21 | https://adoptium.net |" in md
    assert "   mvn -q -B test" in md and "| 1 | List products | GET http://localhost:8080/products |" in md
    assert "Written for this project by StackShift AI" in md


def test_without_the_model_the_runbook_still_gives_a_guide() -> None:
    report = _report()
    md = render_manual_guide_md(fallback_manual_guide(STATE, report), STATE, report, written_by_model=False)
    assert "| Maven | any recent |" in md
    assert "   mvn -q -B compile" in md and "   mvn -q -B test" in md
    assert "the model could not write a detailed guide" in md
