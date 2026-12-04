"""Repair-loop control: scores, snapshot/rollback, grouping by error message, circle detection."""

from __future__ import annotations

from pathlib import Path

from app.graph.iterations import detect_circle, error_signature, group_failures, restore_snapshot, save_snapshot, score_of


def test_score_orders_by_passed_then_static_then_build() -> None:
    good = {"totals": {"passed": 7}, "build_ok": True, "static": {"ok": True}}
    worse = {"totals": {"passed": 5}, "build_ok": True, "static": {"ok": True}}
    static_fail = {"totals": {"passed": 0}, "build_ok": True, "static": {"ok": False}}
    build_fail = {"totals": {"passed": 0}, "build_ok": False}
    assert score_of(good) > score_of(worse) > score_of(static_fail)
    assert score_of({"totals": {"passed": 0}, "build_ok": True}) > score_of(build_fail)


def test_snapshot_roundtrip_restores_content_and_removes_new_files(tmp_path: Path) -> None:
    target = tmp_path / "target"
    (target / "pkg").mkdir(parents=True)
    (target / "pkg" / "a.py").write_text("v1")
    (target / "b.py").write_text("b1")
    (target / ".mig_venv").mkdir()
    (target / ".mig_venv" / "x").write_text("untracked, must survive")
    save_snapshot(target, ["pkg/a.py", "b.py"], tmp_path / "snap", {"iteration": 0, "score": [6, 1, 1]})

    (target / "pkg" / "a.py").write_text("v2-broken")
    (target / "new.py").write_text("added by repair")
    files = restore_snapshot(target, tmp_path / "snap", ["pkg/a.py", "b.py", "new.py"])

    assert files == ["b.py", "pkg/a.py"]
    assert (target / "pkg" / "a.py").read_text() == "v1"
    assert not (target / "new.py").exists()
    assert (target / ".mig_venv" / "x").exists()


def test_error_signature_normalises() -> None:
    assert error_signature("TypeError: bad <obj at 0x7f00ab>\n  trace...") == "TypeError: bad <obj at 0x?>"
    assert error_signature("") == "(no error message)"


def test_group_failures_same_message_counts_once() -> None:
    failures = [
        {"name": f"t{i}", "outcome": "failed", "message": "TypeError: 'Config' object is not subscriptable",
         "baseline_result": "passed", "files": ["tests/test_c.py"]}
        for i in range(20)
    ] + [
        {"name": "t_404", "outcome": "failed", "message": "assert 404 == 200", "baseline_result": "passed"},
        {"name": "t_old", "outcome": "failed", "message": "assert 404 == 200", "baseline_result": "failed"},
        {"name": "static:undefined_name:app.py:3", "outcome": "error", "message": "assert 404 == 200",
         "baseline_result": "not_run", "category": "migration_defect", "files": ["app.py"]},
    ]
    groups = group_failures(failures)
    assert len(groups) == 4  # config group, 404 group, baseline-failing 404 group, static issue
    config = next(g for g in groups if "Config" in g["signature"])
    assert config["count"] == 20 and config["files"] == ["tests/test_c.py"]
    assert config["name"].startswith("G1: ") and "(20 test(s))" in config["name"]
    assert next(g for g in groups if g["tests"] == ["t_old"])["baseline_result"] == "failed"
    assert next(g for g in groups if g.get("category"))["files"] == ["app.py"]


def _h(i: int, sigs: list[str], passed: int) -> dict:
    return {"iteration": i, "signatures": sigs, "score": [passed, 1, 1]}


def test_detect_circle_error_comes_back() -> None:
    history = [_h(0, ["init_db missing arg"], 0), _h(1, ["Config not subscriptable"], 0),
               _h(2, ["404"], 2), _h(3, ["Config not subscriptable"], 2)]
    assert "came back" in detect_circle(history)


def test_detect_circle_stagnation_over_two_iterations() -> None:
    assert detect_circle([_h(0, ["a"], 6), _h(1, ["b"], 6), _h(2, ["c"], 5)]) is not None
    assert "did not improve" in detect_circle([_h(0, ["a"], 6), _h(1, ["b"], 6), _h(2, ["c"], 6)])


def test_detect_circle_none_while_improving() -> None:
    assert detect_circle([_h(0, ["a"], 1)]) is None
    assert detect_circle([_h(0, ["a"], 1), _h(1, ["b"], 2)]) is None
    assert detect_circle([_h(0, ["a"], 1), _h(1, ["b"], 2), _h(2, ["c"], 4)]) is None
    # an error that never disappeared is not a "came back" circle
    assert detect_circle([_h(0, ["a"], 1), _h(1, ["a"], 3)]) is None
