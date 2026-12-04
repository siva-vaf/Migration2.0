"""Deterministic project inventory: languages, manifests, entry points, tests, hashes."""

from __future__ import annotations

import hashlib
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

LANG_BY_EXT: dict[str, str] = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".java": "Java", ".kt": "Kotlin",
    ".kts": "Kotlin", ".scala": "Scala", ".groovy": "Groovy", ".go": "Go", ".rs": "Rust", ".cs": "C#",
    ".fs": "F#", ".vb": "VB.NET", ".rb": "Ruby", ".php": "PHP", ".c": "C", ".h": "C", ".cpp": "C++",
    ".hpp": "C++", ".cc": "C++", ".swift": "Swift", ".m": "Objective-C", ".sql": "SQL", ".sh": "Shell",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".vue": "Vue", ".svelte": "Svelte",
    ".yaml": "YAML", ".yml": "YAML", ".json": "JSON", ".xml": "XML", ".toml": "TOML", ".ini": "INI",
    ".cfg": "INI", ".md": "Markdown", ".rst": "reStructuredText", ".txt": "Text", ".jinja": "Jinja",
    ".j2": "Jinja", ".properties": "Properties", ".gradle": "Gradle",
}
CODE_LANGUAGES = frozenset(
    {"Python", "JavaScript", "TypeScript", "Java", "Kotlin", "Scala", "Groovy", "Go", "Rust", "C#", "F#",
     "VB.NET", "Ruby", "PHP", "C", "C++", "Swift", "Objective-C", "Vue", "Svelte"}
)
MANIFEST_NAMES = frozenset(
    {"requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile",
     "poetry.lock", "package.json", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
     "go.mod", "Cargo.toml", "Gemfile", "composer.json", "Makefile", "tox.ini", "pytest.ini",
     "tsconfig.json", "jest.config.js", "global.json"}
)
MANIFEST_SUFFIXES = (".csproj", ".fsproj", ".vbproj", ".sln")
BINARY_EXTS = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".pdf", ".zip", ".gz", ".tar", ".jar",
     ".war", ".ear", ".whl", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".wav", ".avi",
     ".mov", ".db", ".sqlite", ".sqlite3", ".bin", ".dat", ".xlsx", ".docx", ".pptx", ".so", ".dll"}
)
ENTRY_POINT_NAMES = frozenset(
    {"app.py", "main.py", "manage.py", "wsgi.py", "asgi.py", "server.py", "run.py", "__main__.py",
     "index.js", "server.js", "app.js", "main.ts", "index.ts", "main.go", "Main.java", "Application.java",
     "Program.cs", "main.rs"}
)
_TEST_PATTERNS = (
    re.compile(r"(^|/)test_[^/]+\.py$"), re.compile(r"(^|/)[^/]+_test\.(py|go)$"),
    re.compile(r"\.(test|spec)\.[jt]sx?$"), re.compile(r"(^|/)src/test/"), re.compile(r"(^|/)__tests__/"),
    re.compile(r"(^|/)[^/]*Tests?\.(java|kt|cs)$"), re.compile(r"(^|/)conftest\.py$"),
    # Django / unittest conventions: app/tests.py and app/tests/*.py
    re.compile(r"(^|/)tests\.py$"), re.compile(r"(^|/)tests/(.+/)?[^/]+\.py$"),
)
_SIGNATURE_RE = re.compile(
    r"^\s*(?:@[\w.]+.*|(?:async\s+)?def\s+\w+.*|class\s+\w+.*|(?:export\s+)?(?:async\s+)?function\s+\w+.*|"
    r"export\s+(?:default\s+)?(?:const|let|class|interface|type)\s+\w+.*|"
    r"(?:public|protected|private|internal)\s+[\w<>\[\],\s]+\(.*|func\s+.*|fn\s+\w+.*|pub\s+fn\s+\w+.*|"
    r"(?:from\s+\S+\s+)?import\s+.*|package\s+.*)$"
)


@dataclass
class FileInfo:
    path: str
    size: int
    sha256: str
    language: str
    is_binary: bool
    is_test: bool
    is_manifest: bool


@dataclass
class Inventory:
    files: list[FileInfo] = field(default_factory=list)
    languages: dict[str, int] = field(default_factory=dict)
    manifests: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    test_files: list[str] = field(default_factory=list)

    @property
    def is_python(self) -> bool:
        """True if the project looks like a Python project."""
        names = {PurePosixPath(m).name for m in self.manifests}
        py_manifest = bool(names & {"requirements.txt", "pyproject.toml", "setup.py", "Pipfile", "setup.cfg"})
        return py_manifest or self.languages.get("Python", 0) > 0

    def to_dict(self) -> dict:
        """JSON-serialisable representation."""
        data = asdict(self)
        data["is_python"] = self.is_python
        return data


def sha256_file(path: Path) -> str:
    """SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_binary_file(path: Path) -> bool:
    """Heuristic: known binary extension, NUL byte, or undecodable as UTF-8."""
    if path.suffix.lower() in BINARY_EXTS:
        return True
    try:
        with open(path, "rb") as fh:
            head = fh.read(8192)
    except OSError:
        return True
    if b"\x00" in head:
        return True
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        return exc.start < len(head) - 4  # tolerate a multibyte char cut at the boundary
    return False


def is_test_path(rel: str) -> bool:
    """True if a relative POSIX path looks like a test file."""
    rel = rel.replace("\\", "/")
    return any(p.search(rel) for p in _TEST_PATTERNS)


def is_manifest_path(rel: str) -> bool:
    name = PurePosixPath(rel).name
    return name in MANIFEST_NAMES or name.endswith(MANIFEST_SUFFIXES) or name.startswith("requirements")


def language_of(rel: str) -> str:
    return LANG_BY_EXT.get(PurePosixPath(rel).suffix.lower(), "Other")


def iter_files(root: Path, exclude_dirs: frozenset[str] = frozenset()) -> list[str]:
    """Sorted relative POSIX paths of all regular files under ``root`` (no symlinks)."""
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in exclude_dirs and not os.path.islink(os.path.join(dirpath, d)))
        for name in filenames:
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                continue
            out.append(Path(full).relative_to(root).as_posix())
    return sorted(out)


def build_inventory(root: Path) -> Inventory:
    """Walk ``root`` and build a deterministic :class:`Inventory`."""
    inv = Inventory()
    counts: Counter[str] = Counter()
    for rel in iter_files(root):
        full = root / rel
        binary = is_binary_file(full)
        lang = "Binary" if binary else language_of(rel)
        info = FileInfo(
            path=rel, size=full.stat().st_size, sha256=sha256_file(full), language=lang,
            is_binary=binary, is_test=is_test_path(rel), is_manifest=is_manifest_path(rel),
        )
        inv.files.append(info)
        if lang in CODE_LANGUAGES:
            counts[lang] += 1
        if info.is_manifest:
            inv.manifests.append(rel)
        if info.is_test and not binary:
            inv.test_files.append(rel)
        if PurePosixPath(rel).name in ENTRY_POINT_NAMES:
            inv.entry_points.append(rel)
    inv.languages = dict(counts.most_common())
    return inv


def extract_signatures(text: str, max_lines: int = 80) -> str:
    """Return a compact outline (imports, classes, functions, decorators) of source text."""
    lines = [line.rstrip() for line in text.splitlines() if _SIGNATURE_RE.match(line)]
    if len(lines) > max_lines:
        lines = lines[:max_lines] + [f"... ({len(lines) - max_lines} more)"]
    return "\n".join(lines)


def read_text(path: Path, limit: int | None = None) -> str:
    """Read a text file as UTF-8 (replacing undecodable bytes), optionally truncated."""
    text = path.read_text(encoding="utf-8", errors="replace")
    return text if limit is None or len(text) <= limit else text[:limit] + "\n... [truncated]"
