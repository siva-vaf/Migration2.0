"""Extra test files merged into a project's code archive."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.tools.zip_safe import UnsafeArchiveError
from app.workbench.source_archive import merge_tests, read_tests

LIMIT = 10 * 1024 * 1024


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


def _names(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {i.filename: zf.read(i).decode() for i in zf.infolist() if not i.is_dir()}


def test_tests_go_inside_the_code_archives_top_folder_and_replace_same_paths() -> None:
    code = _zip({"shop/app.py": "app", "shop/tests/test_a.py": "old"})
    tests = read_tests(_zip({"tests/test_a.py": "new", "tests/test_b.py": "b"}), max_entries=100, max_total_bytes=LIMIT)
    merged, replaced = merge_tests(code, tests, max_total_bytes=LIMIT)
    assert _names(merged) == {"shop/app.py": "app", "shop/tests/test_a.py": "new", "shop/tests/test_b.py": "b"}
    assert replaced == ["tests/test_a.py"]


def test_tests_go_to_the_root_when_the_code_has_no_top_folder() -> None:
    merged, replaced = merge_tests(_zip({"app.py": "app", "lib/x.py": "x"}), {"tests/test_b.py": b"b"},
                                   max_total_bytes=LIMIT)
    assert set(_names(merged)) == {"app.py", "lib/x.py", "tests/test_b.py"} and replaced == []


@pytest.mark.parametrize("name", ["../evil.py", "/etc/passwd", "C:/x.py"])
def test_unsafe_test_paths_are_refused(name: str) -> None:
    with pytest.raises(UnsafeArchiveError):
        read_tests(_zip({name: "x"}), max_entries=100, max_total_bytes=LIMIT)


def test_size_and_emptiness_limits() -> None:
    with pytest.raises(UnsafeArchiveError, match="size limit"):
        read_tests(_zip({"tests/big.py": "x" * 5000}), max_entries=100, max_total_bytes=1000)
    with pytest.raises(UnsafeArchiveError, match="no files"):
        read_tests(_zip({}), max_entries=100, max_total_bytes=LIMIT)
    with pytest.raises(UnsafeArchiveError, match="not a valid ZIP"):
        read_tests(b"not a zip", max_entries=100, max_total_bytes=LIMIT)
