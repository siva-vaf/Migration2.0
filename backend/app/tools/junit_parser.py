"""JUnit XML parsing and test-command augmentation.

Per-test pass/fail always comes from real tool output (JUnit XML), never from the LLM.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

from app.schemas import TestTotals

logger = logging.getLogger(__name__)

REPORT_DIR = ".mig_reports"
DEFAULT_JUNIT_GLOBS = (
    f"{REPORT_DIR}/**/*.xml",
    "target/surefire-reports/*.xml",
    "target/failsafe-reports/*.xml",
    "build/test-results/**/*.xml",
    "junit*.xml",
    "reports/junit*.xml",
)
MAX_XML_BYTES = 20 * 1024 * 1024


@dataclass
class TestCaseResult:
    __test__ = False
    name: str
    outcome: str  # passed | failed | error | skipped
    message: str = ""
    time_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _case_name(case: ET.Element) -> str:
    classname = (case.get("classname") or "").strip()
    name = (case.get("name") or "").strip()
    return f"{classname}::{name}" if classname else name


def parse_junit_xml(source: str | Path) -> list[TestCaseResult]:
    """Parse a JUnit XML document (path or XML text) into test case results.

    Supports ``<testsuites>``, nested ``<testsuite>`` and bare ``<testcase>`` roots.
    Malformed documents yield an empty list (logged), never an exception.
    """
    try:
        if isinstance(source, Path):
            if source.stat().st_size > MAX_XML_BYTES:
                logger.warning("junit file too large, ignored: %s", source.name)
                return []
            text = source.read_text(encoding="utf-8", errors="replace")
        else:
            text = source
        root = ET.fromstring(text)
    except (ET.ParseError, OSError) as exc:
        logger.warning("could not parse junit xml: %s", exc)
        return []
    results: list[TestCaseResult] = []
    for case in root.iter("testcase"):
        outcome, message = "passed", ""
        for tag, mapped in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            child = case.find(tag)
            if child is not None:
                outcome = mapped
                message = (child.get("message") or child.text or "")[:2000]
                break
        try:
            duration = float(case.get("time") or 0.0)
        except ValueError:
            duration = 0.0
        results.append(TestCaseResult(name=_case_name(case), outcome=outcome, message=message, time_s=duration))
    return results


def collect_junit_results(workspace: Path, globs: list[str] | tuple[str, ...] = ()) -> tuple[list[TestCaseResult], list[str]]:
    """Collect and de-duplicate results from all JUnit files matching ``globs`` under ``workspace``.

    Returns ``(results, relative_paths_of_files_read)``. Later files override earlier ones for
    the same test name.
    """
    seen_files: list[str] = []
    by_name: dict[str, TestCaseResult] = {}
    patterns = list(dict.fromkeys([*DEFAULT_JUNIT_GLOBS, *globs]))
    root = workspace.resolve()
    for pattern in patterns:
        if pattern.startswith(("/", "\\")) or ".." in Path(pattern).parts:
            continue
        for path in sorted(root.glob(pattern)):
            if not path.is_file() or ".mig_venv" in path.parts or "node_modules" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            if rel in seen_files:
                continue
            seen_files.append(rel)
            for result in parse_junit_xml(path):
                result.name = normalize_test_name(result.name, root)
                by_name[result.name] = result
    for path in sorted(root.glob(f"{REPORT_DIR}/jest_*.json")):
        seen_files.append(path.relative_to(root).as_posix())
        for result in parse_jest_json(path, root):
            by_name[result.name] = result
    return list(by_name.values()), seen_files


_JEST_STATUS = {"passed": "passed", "failed": "failed", "pending": "skipped", "skipped": "skipped",
                "todo": "skipped", "disabled": "skipped", "focused": "passed"}


def parse_jest_json(path: Path, workspace: Path) -> list[TestCaseResult]:
    """Parse Jest's built-in ``--json`` report. Names: ``<test file>::<describe> > <test>``.

    A suite that fails to run (e.g. import error) yields one ``error`` entry for that file.
    """
    try:
        if path.stat().st_size > MAX_XML_BYTES:
            return []
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as exc:
        logger.warning("could not parse jest json: %s", exc)
        return []
    root = str(workspace.resolve()).replace("\\", "/").lower()
    results: list[TestCaseResult] = []
    for suite in data.get("testResults") or []:
        file = str(suite.get("name") or suite.get("testFilePath") or "").replace("\\", "/")
        if file.lower().startswith(root):
            file = file[len(root):].lstrip("/")
        cases = suite.get("assertionResults") or []
        for case in cases:
            title = " > ".join([*(case.get("ancestorTitles") or []), case.get("title") or ""])
            message = "\n".join(case.get("failureMessages") or [])[:2000]
            results.append(TestCaseResult(name=f"{file}::{title}", outcome=_JEST_STATUS.get(case.get("status"), "error"),
                                          message=message, time_s=float(case.get("duration") or 0) / 1000))
        if not cases and suite.get("status") == "failed":
            results.append(TestCaseResult(name=f"{file}::<suite>", outcome="error",
                                          message=str(suite.get("message") or "test suite failed to run")[:2000]))
    return results


def normalize_test_name(name: str, workspace: Path) -> str:
    """Strip a workspace-location prefix from a dotted JUnit classname.

    If pytest picked a rootdir *above* the workspace, classnames look like
    ``data.jobs.<id>.work.target.tests.test_x::test_y``; baseline and target would then
    never match. The longest dotted suffix of the workspace path is removed.
    """
    parts = [p for p in workspace.parts if p not in ("/", "\\") and not p.endswith((":", ":\\", ":/"))]
    for k in range(len(parts), 0, -1):
        prefix = ".".join(parts[-k:]) + "."
        if name.startswith(prefix) and len(name) > len(prefix):
            return name[len(prefix):]
    return name


def totals_of(results: list[TestCaseResult] | list[dict]) -> TestTotals:
    """Aggregate outcome counts."""
    totals = TestTotals()
    for item in results:
        outcome = item["outcome"] if isinstance(item, dict) else item.outcome
        totals.total += 1
        if outcome == "passed":
            totals.passed += 1
        elif outcome == "failed":
            totals.failed += 1
        elif outcome == "error":
            totals.errors += 1
        elif outcome == "skipped":
            totals.skipped += 1
    return totals


def _is_pytest(argv: list[str]) -> bool:
    exe = Path(argv[0]).name.lower()
    if exe.startswith("pytest"):
        return True
    return exe.startswith("python") and len(argv) >= 3 and argv[1] == "-m" and argv[2] == "pytest"


ISOLATED_PYTEST_INI = f"{REPORT_DIR}/pytest.ini"


def has_own_pytest_config(workspace: Path) -> bool:
    """True if the project root defines its own pytest configuration."""
    if (workspace / "pytest.ini").is_file() or (workspace / ".pytest.ini").is_file():
        return True
    for name, marker in (("pyproject.toml", "[tool.pytest"), ("tox.ini", "[pytest]"), ("setup.cfg", "[tool:pytest]")):
        path = workspace / name
        if path.is_file() and marker in path.read_text(encoding="utf-8", errors="replace"):
            return True
    return False


def prepare_pytest_isolation(workspace: Path) -> bool:
    """Write an empty pytest config under ``.mig_reports`` when the project has none, so pytest
    never picks up a configuration file from a parent directory (e.g. the platform's own)."""
    if has_own_pytest_config(workspace):
        return False
    ini = workspace / ISOLATED_PYTEST_INI
    ini.parent.mkdir(parents=True, exist_ok=True)
    ini.write_text("[pytest]\n", encoding="utf-8")
    return True


def _jest_script(workspace: Path | None) -> bool:
    if workspace is None or not (workspace / "package.json").is_file():
        return False
    try:
        scripts = json.loads((workspace / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, ValueError):
        return False
    test = str(scripts.get("test") or "")
    return bool(re.match(r"^\s*jest(\s|$)", test))


def _augment_jest(cmd: str, argv: list[str], index: int, workspace: Path | None) -> str | None:
    """Add Jest's built-in JSON report (no extra packages needed)."""
    if "--json" in argv:
        return None
    report = f"--json --outputFile={REPORT_DIR}/jest_{index}.json"
    exe = Path(argv[0]).name.lower().removesuffix(".cmd")
    if exe in ("npx", "jest") and any(Path(a).name.lower() in ("jest", "jest.js") for a in argv[:2]):
        return f"{cmd} {report}"
    if exe == "npm" and (argv[1:2] in (["test"], ["t"]) or argv[1:3] == ["run", "test"]):
        if _jest_script(workspace):
            return f"{cmd} {report}" if "--" in argv else f"{cmd} -- {report}"
    return None


def augment_test_command(cmd: str, index: int, isolate_config: bool = False, workspace: Path | None = None) -> str:
    """Add machine-readable result output to known test runners.

    pytest gets ``--junitxml=.mig_reports/junit_<index>.xml`` (unless it has one) and
    ``--rootdir=.`` so test names are workspace-relative. With ``isolate_config`` it also gets
    ``-c .mig_reports/pytest.ini`` (see :func:`prepare_pytest_isolation`).
    Unknown runners are returned unchanged (their default report locations are globbed).
    """
    try:
        argv = shlex.split(cmd, posix=True)
    except ValueError:
        return cmd
    if not argv:
        return cmd
    jest = _augment_jest(cmd, argv, index, workspace)
    if jest:
        return jest
    if not _is_pytest(argv):
        return cmd
    extra = []
    if not any(a.startswith(("--junitxml", "--junit-xml")) for a in argv):
        extra.append(f"--junitxml={REPORT_DIR}/junit_{index}.xml")
    if not any(a.startswith("--rootdir") for a in argv):
        extra.append("--rootdir=.")
    if isolate_config and not any(a == "-c" or a.startswith(("--config-file", "-c=")) for a in argv):
        extra.append(f"-c {ISOLATED_PYTEST_INI}")
    return " ".join([cmd, *extra])
