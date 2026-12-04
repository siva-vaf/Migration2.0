"""Inventory, PDF text, diffing and redaction helpers."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app.security import REDACTED, RedactingFilter, redact, registry
from app.tools.diffing import manifest_dependency_diff, unified_diff_trees
from app.tools.inventory import build_inventory, extract_signatures, is_test_path
from app.tools.pdf_text import InvalidPdfError, chunk_text, extract_pdf_text, select_relevant_chunks, validate_pdf
from tests.helpers import make_pdf


def test_inventory_detects_language_manifests_tests(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("def f():\n    return 1\n")
    (tmp_path / "requirements.txt").write_text("flask\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_app.py").write_text("def test_x():\n    assert True\n")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0")
    inv = build_inventory(tmp_path)
    assert inv.languages == {"Python": 2}
    assert inv.manifests == ["requirements.txt"]
    assert inv.test_files == ["tests/test_app.py"]
    assert "app.py" in inv.entry_points
    assert inv.is_python
    assert next(f for f in inv.files if f.path == "logo.png").is_binary


def test_is_test_path() -> None:
    assert is_test_path("tests/test_api.py")
    assert is_test_path("src/test/java/FooTest.java")
    assert is_test_path("web/app.spec.ts")
    assert not is_test_path("app/models.py")
    # Django / unittest conventions
    assert is_test_path("library/tests.py")
    assert is_test_path("library/tests/test_views.py") and is_test_path("library/tests/factories.py")
    assert not is_test_path("library/contests.py") and not is_test_path("library/latests.py")


def test_extract_signatures() -> None:
    src = "import os\n\nclass A:\n    def m(self, x):\n        return x\n\n@app.get('/')\ndef index():\n    pass\n"
    sig = extract_signatures(src)
    assert "class A:" in sig and "def m(self, x):" in sig and "@app.get('/')" in sig and "return x" not in sig


def test_pdf_roundtrip_and_chunks(tmp_path: Path) -> None:
    pdf = tmp_path / "doc.pdf"
    pdf.write_bytes(make_pdf(["Use FastAPI routers.", "Replace jsonify with dict returns."]))
    assert validate_pdf(pdf) == 1
    text = extract_pdf_text(pdf)
    assert "FastAPI" in text
    chunks = chunk_text("para one\n\n" + "x" * 50 + "\n\npara three", chunk_chars=30)
    assert all(len(c) <= 30 for c in chunks)
    picked = select_relevant_chunks(["database migrations alembic", "fastapi router dependency"], "fastapi router", k=1)
    assert picked == ["fastapi router dependency"]


def test_invalid_pdf(tmp_path: Path) -> None:
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(InvalidPdfError):
        validate_pdf(bad)


def test_diff_and_dependency_changes(tmp_path: Path) -> None:
    src, tgt = tmp_path / "src", tmp_path / "tgt"
    src.mkdir()
    tgt.mkdir()
    (src / "requirements.txt").write_text("flask==2.0\npytest\n")
    (tgt / "requirements.txt").write_text("fastapi>=0.115\npytest\nhttpx\n")
    (src / "a.py").write_text("x = 1\n")
    (tgt / "a.py").write_text("x = 2\n")
    patch = unified_diff_trees(src, tgt)
    assert "-x = 1" in patch and "+x = 2" in patch
    changes = {(c["name"], c["change"]) for c in manifest_dependency_diff(src, tgt)}
    assert changes == {("flask", "removed"), ("fastapi", "added"), ("httpx", "added")}


def test_redaction_registry_and_logging_filter(caplog: pytest.LogCaptureFixture) -> None:
    secret = "AIzaSyTEST-redaction-secret-0001"
    registry.register(secret)
    try:
        assert redact(f"error calling api with key={secret}") == f"error calling api with key={REDACTED}"
        assert secret.encode() not in registry.redact_bytes(f"x{secret}y".encode())
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "bad key %s", (secret,), None)
        RedactingFilter().filter(record)
        assert secret not in record.getMessage()
    finally:
        registry.unregister(secret)
    assert redact(secret) == secret  # no longer registered
    assert redact("short") == "short"
