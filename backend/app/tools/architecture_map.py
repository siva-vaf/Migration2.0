"""Architecture map of a code base, built only from its files (no model call).

Every code file becomes a node in a layer (entry point, API, validation and errors, services, data,
configuration, tests, other), and every import between two files of the project becomes an edge.
Imports are resolved for Python, JavaScript/TypeScript and Java/Kotlin; other languages get nodes
without edges. Large projects are folded into one node per folder so the diagram stays readable.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from app.tools.inventory import CODE_LANGUAGES, LANG_BY_EXT

LAYERS: list[tuple[str, str]] = [
    ("entry", "Entry point"),
    ("api", "API / routes"),
    ("support", "Validation & errors"),
    ("logic", "Services & logic"),
    ("data", "Data access"),
    ("config", "Configuration"),
    ("other", "Other code"),
    ("tests", "Tests"),
]
MAX_FILE_NODES = 120

_TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs", "testing"}
_NAME_LAYERS: list[tuple[str, set[str]]] = [
    ("config", {"config", "configs", "settings", "configuration", "constants", "env", "environment"}),
    ("api", {"routes", "route", "router", "routers", "views", "view", "controllers", "controller", "endpoints",
             "endpoint", "api", "apis", "handlers", "resources", "resource", "rest", "web", "pages"}),
    ("support", {"validation", "validators", "validator", "schemas", "schema", "serializers", "serializer", "dto",
                 "dtos", "errors", "error", "exceptions", "exception", "middleware", "middlewares", "auth",
                 "security", "forms", "requests", "responses"}),
    ("logic", {"services", "service", "usecases", "usecase", "domain", "logic", "core", "managers", "manager",
               "business", "workers", "tasks", "jobs"}),
    ("data", {"db", "database", "repository", "repositories", "repo", "repos", "dao", "daos", "models", "model",
              "entities", "entity", "orm", "migrations", "store", "stores", "persistence", "storage", "crud"}),
]
_ENTRY_NAMES = {"main", "run", "app", "server", "index", "manage", "wsgi", "asgi", "application", "program",
                "startup", "bootstrap", "cli"}
_CONTENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("entry", re.compile(r"Flask\(__name__|=\s*FastAPI\(|express\(\)|SpringApplication\.run|"
                         r"if __name__ == ['\"]__main__['\"]|uvicorn\.run\(|app\.listen\(|static void main\(")),
    ("api", re.compile(r"@\w+\.(route|get|post|put|patch|delete)\(|APIRouter\(|Blueprint\(|@RestController|"
                       r"@(Get|Post|Put|Delete|Request)Mapping|router\.(get|post|put|patch|delete)\(")),
    ("data", re.compile(r"\bsqlite3\b|sqlalchemy|\bSession\b\(|@Entity\b|mongoose|\bcursor\(\)|"
                        r"JpaRepository|\.execute\(\s*['\"](SELECT|INSERT|UPDATE|DELETE)", re.I)),
]


@dataclass
class Node:
    id: str
    label: str
    layer: str
    language: str
    files: int = 1
    change: str = ""


@dataclass
class Graph:
    nodes: list[Node] = field(default_factory=list)
    edges: list[tuple[str, str]] = field(default_factory=list)
    grouped: bool = False

    def as_dict(self) -> dict:
        used = {n.layer for n in self.nodes}
        return {
            "layers": [{"key": k, "label": label} for k, label in LAYERS if k in used],
            "nodes": [n.__dict__ for n in self.nodes],
            "edges": [{"source": s, "target": t} for s, t in self.edges],
            "grouped": self.grouped,
        }


def language_of(path: str) -> str | None:
    lang = LANG_BY_EXT.get(PurePosixPath(path).suffix.lower())
    return lang if lang in CODE_LANGUAGES else None


def common_root(paths: Iterable[str]) -> str:
    """The folder every path starts with (e.g. the ZIP's top folder), with a trailing slash, or ''."""
    dirs = [p.split("/")[:-1] for p in paths]
    if not dirs:
        return ""
    prefix = dirs[0]
    for d in dirs[1:]:
        while d[: len(prefix)] != prefix:
            prefix = prefix[:-1]
    return "/".join(prefix) + "/" if prefix else ""


def classify(path: str, text: str) -> str:
    parts = [p.lower() for p in PurePosixPath(path).parts]
    stem = PurePosixPath(parts[-1]).stem
    base = stem.split(".")[0]
    if (any(p in _TEST_DIRS for p in parts[:-1]) or base.startswith("test_") or base == "conftest"
            or stem.endswith((".test", ".spec", "_test")) or re.search(r"Tests?$", PurePosixPath(path).stem)):
        return "tests"
    words = {base, *parts[:-1]}
    for layer, names in _NAME_LAYERS:
        if base in names:
            return layer
    if base in _ENTRY_NAMES and len(parts) <= 3:
        return "entry"
    sample = text[:20000]
    for layer, pattern in _CONTENT_RULES:
        if pattern.search(sample):
            return layer
    for layer, names in _NAME_LAYERS:  # folder names decide last: app/models/user.py -> data
        if words & names:
            return layer
    if base == "__init__":
        return "other"
    return "other"


# ------------------------------------------------------------------ import resolution
_PY_IMPORT = re.compile(r"^[ \t]*import[ \t]+([\w.]+(?:[ \t]*,[ \t]*[\w.]+)*)", re.M)
_PY_FROM = re.compile(r"^[ \t]*from[ \t]+(\.*[\w.]*)[ \t]+import[ \t]+\(?([\w.*, \t]*)", re.M)
_JS_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)['"]([^'"\n]+)['"]""")
_JAVA_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.M)
_JAVA_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)", re.M)
_JS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")


def _python_modules(paths: list[str]) -> dict[str, str]:
    """Dotted module name -> path, for every way the module could be imported (any folder as root)."""
    index: dict[str, str] = {}
    for path in paths:
        if not path.endswith(".py"):
            continue
        parts = path[:-3].split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        for i in range(len(parts)):
            index.setdefault(".".join(parts[i:]), path)
    return index


def _python_imports(path: str, text: str, index: dict[str, str]) -> set[str]:
    found: set[str] = set()

    def resolve(module: str) -> None:
        while module:
            if module in index:
                found.add(index[module])
                return
            module = module.rpartition(".")[0]

    for match in _PY_IMPORT.finditer(text):
        for name in match.group(1).split(","):
            resolve(name.strip())
    package = path.split("/")[:-1]
    for match in _PY_FROM.finditer(text):
        module, names = match.group(1), [n.strip().split(" ")[0] for n in match.group(2).split(",")]
        if module.startswith("."):
            dots = len(module) - len(module.lstrip("."))
            base = package[: len(package) - (dots - 1)] if dots - 1 <= len(package) else []
            rest = module.lstrip(".")
            module = ".".join([*base, *([rest] if rest else [])])
        for name in names:
            if name and name != "*":
                before = len(found)
                resolve(f"{module}.{name}" if module else name)
                if len(found) > before:
                    continue
            resolve(module)
    found.discard(path)
    return found


def _js_imports(path: str, text: str, known: set[str]) -> set[str]:
    found: set[str] = set()
    folder = posixpath.dirname(path)
    for match in _JS_IMPORT.finditer(text):
        spec = match.group(1)
        if not spec.startswith("."):
            continue
        base = posixpath.normpath(posixpath.join(folder, spec))
        candidates = [base, *(base + e for e in _JS_EXTS), *(f"{base}/index{e}" for e in _JS_EXTS)]
        if base.endswith(".js"):  # TypeScript imports written with .js
            candidates += [base[:-3] + ".ts", base[:-3] + ".tsx"]
        hit = next((c for c in candidates if c in known), None)
        if hit and hit != path:
            found.add(hit)
    return found


def _java_index(files: dict[str, str]) -> dict[str, str]:
    index: dict[str, str] = {}
    for path, text in files.items():
        if path.endswith((".java", ".kt")):
            pkg = _JAVA_PACKAGE.search(text)
            name = PurePosixPath(path).stem
            index[f"{pkg.group(1)}.{name}" if pkg else name] = path
    return index


def _java_imports(path: str, text: str, index: dict[str, str]) -> set[str]:
    found = {index[m.group(1)] for m in _JAVA_IMPORT.finditer(text) if m.group(1) in index}
    pkg = _JAVA_PACKAGE.search(text)
    if pkg:  # same-package classes need no import: count the ones that are referenced
        prefix = pkg.group(1) + "."
        for fqn, other in index.items():
            short = fqn[len(prefix):]
            if fqn.startswith(prefix) and "." not in short and re.search(rf"\b{re.escape(short)}\b", text):
                found.add(other)
    found.discard(path)
    return found


# ------------------------------------------------------------------ graph
def build_graph(files: dict[str, str], changes: dict[str, str] | None = None) -> Graph:
    """``files``: path -> text (non-code files are ignored). ``changes``: path -> added/modified/unchanged."""
    code = {p: t for p, t in files.items() if language_of(p) and "__MACOSX/" not in p}
    root = common_root(code)
    paths = sorted(code)
    py_index = _python_modules([p[len(root):] for p in paths])  # paths relative to the project root
    java_index = _java_index(code)
    known = set(paths)

    nodes = [Node(id=p, label=p[len(root):], layer=classify(p[len(root):], code[p]), language=language_of(p) or "",
                  change=(changes or {}).get(p, "")) for p in paths]
    edges: set[tuple[str, str]] = set()
    for p in paths:
        text, lang = code[p], language_of(p)
        if lang == "Python":
            targets = {root + t for t in _python_imports(p[len(root):], text, py_index)}
        elif lang in ("JavaScript", "TypeScript", "Vue", "Svelte"):
            targets = _js_imports(p, text, known)
        elif lang in ("Java", "Kotlin"):
            targets = _java_imports(p, text, java_index)
        else:
            targets = set()
        edges.update((p, t) for t in targets)

    graph = Graph(nodes=nodes, edges=sorted(edges))
    return _fold(graph, root) if len(nodes) > MAX_FILE_NODES else graph


def _fold(graph: Graph, root: str) -> Graph:
    """One node per folder (and layer), for projects too large to show file by file."""
    owner: dict[str, str] = {}
    groups: dict[str, Node] = {}
    for n in graph.nodes:
        folder = posixpath.dirname(n.label) or "."
        key = f"{folder}/*{n.layer}"
        owner[n.id] = key
        g = groups.get(key)
        if g is None:
            groups[key] = Node(id=key, label=f"{folder}/", layer=n.layer, language=n.language, files=1,
                               change=n.change)
        else:
            g.files += 1
            if g.language != n.language:
                g.language = "mixed"
            if g.change != n.change:
                g.change = "modified" if n.change or g.change else ""
    edges = sorted({(owner[s], owner[t]) for s, t in graph.edges if owner[s] != owner[t]})
    return Graph(nodes=sorted(groups.values(), key=lambda n: n.label), edges=edges, grouped=True)
