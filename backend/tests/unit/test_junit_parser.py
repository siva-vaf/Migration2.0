"""JUnit XML parsing and pytest command augmentation."""

from __future__ import annotations

from pathlib import Path

from app.tools.junit_parser import augment_test_command, collect_junit_results, parse_junit_xml, totals_of

XML = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="4">
    <testcase classname="tests.test_app" name="test_ok" time="0.01"/>
    <testcase classname="tests.test_app" name="test_bad" time="0.02"><failure message="assert 1 == 2">trace</failure></testcase>
    <testcase classname="tests.test_app" name="test_err"><error message="boom"/></testcase>
    <testcase classname="tests.test_app" name="test_skip"><skipped message="nope"/></testcase>
  </testsuite>
</testsuites>"""


def test_parse_outcomes() -> None:
    results = {r.name: r.outcome for r in parse_junit_xml(XML)}
    assert results == {
        "tests.test_app::test_ok": "passed",
        "tests.test_app::test_bad": "failed",
        "tests.test_app::test_err": "error",
        "tests.test_app::test_skip": "skipped",
    }
    totals = totals_of(parse_junit_xml(XML))
    assert (totals.total, totals.passed, totals.failed, totals.errors, totals.skipped) == (4, 1, 1, 1, 1)


def test_single_testsuite_root_and_malformed() -> None:
    assert parse_junit_xml('<testsuite><testcase name="t"/></testsuite>')[0].name == "t"
    assert parse_junit_xml("<testsuite><testcase") == []


def test_collect_from_workspace(tmp_path: Path) -> None:
    (tmp_path / ".mig_reports").mkdir()
    (tmp_path / ".mig_reports" / "junit_0.xml").write_text(XML)
    (tmp_path / "target" / "surefire-reports").mkdir(parents=True)
    (tmp_path / "target" / "surefire-reports" / "TEST-x.xml").write_text('<testsuite><testcase classname="X" name="y"/></testsuite>')
    results, files = collect_junit_results(tmp_path)
    assert len(results) == 5
    assert ".mig_reports/junit_0.xml" in files


def test_augment_pytest_commands() -> None:
    assert augment_test_command("python -m pytest -q", 0) == \
        "python -m pytest -q --junitxml=.mig_reports/junit_0.xml --rootdir=."
    assert "--junitxml=.mig_reports/junit_2.xml" in augment_test_command("pytest", 2)
    assert augment_test_command("pytest --junitxml=x.xml --rootdir=.", 0) == "pytest --junitxml=x.xml --rootdir=."
    assert augment_test_command("pytest", 0, isolate_config=True).endswith("-c .mig_reports/pytest.ini")
    assert augment_test_command("npm test", 0, isolate_config=True) == "npm test"


def test_augment_jest_commands(tmp_path: Path) -> None:
    assert augment_test_command("npx jest --ci", 0) == "npx jest --ci --json --outputFile=.mig_reports/jest_0.json"
    assert augment_test_command("npx jest --json", 0) == "npx jest --json"
    (tmp_path / "package.json").write_text('{"scripts": {"test": "jest --runInBand"}}')
    assert augment_test_command("npm test", 1, workspace=tmp_path) == "npm test -- --json --outputFile=.mig_reports/jest_1.json"
    (tmp_path / "package.json").write_text('{"scripts": {"test": "mocha"}}')
    assert augment_test_command("npm test", 1, workspace=tmp_path) == "npm test"


def test_parse_jest_json(tmp_path: Path) -> None:
    import json

    from app.tools.junit_parser import parse_jest_json

    ws = tmp_path / "ws"
    (ws / ".mig_reports").mkdir(parents=True)
    report = {"testResults": [
        {"name": str(ws / "tests" / "app.test.js"), "status": "failed", "assertionResults": [
            {"ancestorTitles": ["items API"], "title": "health", "status": "passed", "failureMessages": []},
            {"ancestorTitles": ["items API"], "title": "delete", "status": "failed", "failureMessages": ["expected 204"]},
            {"ancestorTitles": [], "title": "later", "status": "todo", "failureMessages": []},
        ]},
        {"name": str(ws / "tests" / "broken.test.js"), "status": "failed", "message": "Cannot find module", "assertionResults": []},
    ]}
    (ws / ".mig_reports" / "jest_0.json").write_text(json.dumps(report))
    results = {r.name: (r.outcome, r.message) for r in parse_jest_json(ws / ".mig_reports" / "jest_0.json", ws)}
    assert results == {
        "tests/app.test.js::items API > health": ("passed", ""),
        "tests/app.test.js::items API > delete": ("failed", "expected 204"),
        "tests/app.test.js::later": ("skipped", ""),
        "tests/broken.test.js::<suite>": ("error", "Cannot find module"),
    }
    collected, files = collect_junit_results(ws)
    assert len(collected) == 4 and ".mig_reports/jest_0.json" in files


def test_pytest_isolation_only_without_own_config(tmp_path: Path) -> None:
    from app.tools.junit_parser import prepare_pytest_isolation

    assert prepare_pytest_isolation(tmp_path)
    assert (tmp_path / ".mig_reports" / "pytest.ini").is_file()
    own = tmp_path / "own"
    own.mkdir()
    (own / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts='-q'\n")
    assert not prepare_pytest_isolation(own)


def test_normalize_test_name_strips_workspace_prefix(tmp_path: Path) -> None:
    from app.tools.junit_parser import normalize_test_name

    ws = Path("D:/MigrationProject2.0/data/jobs/abc/work/target")
    assert normalize_test_name("data.jobs.abc.work.target.tests.test_x::test_y", ws) == "tests.test_x::test_y"
    assert normalize_test_name("tests.test_x::test_y", ws) == "tests.test_x::test_y"
