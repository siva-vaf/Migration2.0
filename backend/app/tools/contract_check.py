"""Deterministic contract checker for Python targets (AST only; no code is executed).

Compares the migrated code with the planner's binding :class:`~app.schemas.SharedContract`:

* ``module``                 -> the file exists
* ``function`` / ``class``   -> defined in the contract file; required parameters match the
                               contract signature; every call site passes compatible arguments
* ``config`` / ``constant``  -> the name is defined (or imported) at top level of the contract file
* ``route`` / ``other``      -> not checkable statically (left to tests and the LLM check)

Non-Python targets use the LLM contract check (``app/agents/contract_check.py``).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from app.tools.static_check import StaticIssue

_SKIP_PARAMS = {"self", "cls", "*", "/"}


@dataclass
class ParamSpec:
    required: list[str] = field(default_factory=list)     # positional-or-keyword without default (in order)
    optional: list[str] = field(default_factory=list)
    kwonly_required: list[str] = field(default_factory=list)
    kwonly: list[str] = field(default_factory=list)
    varargs: bool = False
    varkw: bool = False

    @property
    def positional(self) -> list[str]:
        return self.required + self.optional

    @property
    def all_names(self) -> set[str]:
        return set(self.positional) | set(self.kwonly)


def _split_top_level(text: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current)
    return parts


def params_from_signature(signature: str) -> ParamSpec | None:
    """Parse ``name(a, b: int = 1, *, c, **kw) -> X`` into a :class:`ParamSpec`. ``None`` if no parens.

    For a class (``class Foo(Base): def __init__(self, a, b)``) the parameters are those of
    ``__init__``; the base-class list is not a parameter list, so a class signature without
    ``__init__`` gives ``None`` (arity unknown).
    """
    init = signature.find("__init__(")
    if init >= 0:
        signature = signature[init:]
    elif re.match(r"\s*class\s", signature):
        return None
    start = signature.find("(")
    if start < 0:
        return None
    depth, end = 0, -1
    for index in range(start, len(signature)):
        if signature[index] == "(":
            depth += 1
        elif signature[index] == ")":
            depth -= 1
            if depth == 0:
                end = index
                break
    if end < 0:
        return None
    spec, kwonly = ParamSpec(), False
    for raw in _split_top_level(signature[start + 1:end]):
        part = raw.strip()
        if not part:
            continue
        if part == "*":
            kwonly = True
            continue
        if part.startswith("**"):
            spec.varkw = True
            continue
        if part.startswith("*"):
            spec.varargs, kwonly = True, True
            continue
        name = re.split(r"[:=]", part, maxsplit=1)[0].strip()
        if not name.isidentifier() or name in _SKIP_PARAMS:
            continue
        has_default = "=" in part
        if kwonly:
            (spec.kwonly if has_default else spec.kwonly_required).append(name)
            if not has_default:
                spec.kwonly.append(name)
        else:
            (spec.optional if has_default else spec.required).append(name)
    return spec


def params_from_def(node: ast.FunctionDef | ast.AsyncFunctionDef, drop_first: bool = False) -> ParamSpec:
    args = node.args
    positional = [a.arg for a in [*args.posonlyargs, *args.args]]
    defaults = len(args.defaults)
    if drop_first and positional:
        positional = positional[1:]
    split = len(positional) - defaults if defaults else len(positional)
    spec = ParamSpec(required=positional[:max(split, 0)], optional=positional[max(split, 0):],
                     varargs=args.vararg is not None, varkw=args.kwarg is not None)
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        spec.kwonly.append(arg.arg)
        if default is None:
            spec.kwonly_required.append(arg.arg)
    spec.required = [p for p in spec.required if p not in _SKIP_PARAMS]
    return spec


def _callable_params(node: ast.AST) -> ParamSpec | None:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return params_from_def(node)
    if isinstance(node, ast.ClassDef):
        init = next((n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "__init__"), None)
        return params_from_def(init, drop_first=True) if init else None
    return None


def _top_level_names(tree: ast.Module) -> dict[str, ast.AST]:
    names: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for elt in ast.walk(target):
                    if isinstance(elt, ast.Name):
                        names[elt.id] = node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names[node.target.id] = node
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names[(alias.asname or alias.name).split(".")[0]] = node
    return names


def _parse_all(root: Path, files: list[str]) -> dict[str, ast.Module]:
    trees = {}
    for rel in files:
        if rel.endswith(".py") and (root / rel).is_file():
            try:
                trees[rel] = ast.parse((root / rel).read_text(encoding="utf-8", errors="replace"), filename=rel)
            except SyntaxError:
                continue  # reported by the syntax check
    return trees


def _call_problems(call: ast.Call, spec: ParamSpec) -> list[str]:
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return []  # *args / **kwargs at the call site: arity unknown
    problems = []
    n_pos = len(call.args)
    keywords = [k.arg for k in call.keywords]
    if not spec.varargs and n_pos > len(spec.positional):
        problems.append(f"passes {n_pos} positional argument(s) but at most {len(spec.positional)} are accepted")
    covered = set(spec.positional[:n_pos]) | set(keywords)
    missing = [p for p in [*spec.required, *spec.kwonly_required] if p not in covered]
    if missing:
        problems.append(f"missing required argument(s): {', '.join(missing)}")
    if not spec.varkw:
        unknown = [k for k in keywords if k not in spec.all_names]
        if unknown:
            problems.append(f"unexpected keyword argument(s): {', '.join(unknown)}")
    return problems


def check_python_contract(root: Path, target_files: list[str], contract: dict) -> list[StaticIssue]:
    """Return contract violations (definitions and call sites) as static issues of kind ``contract``."""
    items = contract.get("items") or []
    if not items:
        return []
    files = set(target_files)
    trees = _parse_all(root, target_files)
    top = {rel: _top_level_names(tree) for rel, tree in trees.items()}
    issues: list[StaticIssue] = []

    def issue(file: str, line: int, message: str) -> None:
        issues.append(StaticIssue("contract", file, line, message))

    for item in items:
        kind, name, file = item.get("kind"), (item.get("name") or "").strip(), (item.get("file") or "").strip()
        label = f"contract {kind} '{name}'"
        if kind == "module":
            if file and file not in files:
                issue(file, 0, f"{label}: file {file} does not exist")
            continue
        if kind not in ("function", "class", "config", "constant") or not file.endswith(".py") or not name:
            continue
        short = name.split(".")[-1].split("(")[0].strip()
        if not short.isidentifier():
            continue
        if file not in files:
            issue(file, 0, f"{label}: contract file {file} does not exist")
            continue
        names = top.get(file, {})
        node = names.get(short)
        if node is None and kind in ("config", "constant"):
            # config often lives at runtime (e.g. app.state.config): only flag it if the name does
            # not appear in the contract file at all.
            text = (root / file).read_text(encoding="utf-8", errors="replace")
            if not re.search(rf"\b{re.escape(short)}\b", text):
                issue(file, 0, f"{label}: '{short}' does not appear in {file}")
            continue
        if node is None:
            elsewhere = [rel for rel, defs in top.items() if short in defs and isinstance(
                defs[short], (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Assign, ast.AnnAssign))]
            where = f" (found in {', '.join(elsewhere[:3])} instead)" if elsewhere else ""
            issue(file, 0, f"{label}: not defined in {file}{where}")
            continue
        if kind in ("config", "constant"):
            continue
        actual = _callable_params(node)
        expected = params_from_signature(item.get("signature") or "")
        if expected is not None and actual is not None and expected.required != actual.required:
            issue(file, getattr(node, "lineno", 0),
                  f"{label}: definition requires ({', '.join(actual.required) or 'no arguments'}) but the contract "
                  f"signature `{item.get('signature')}` requires ({', '.join(expected.required) or 'no arguments'})")
        spec = actual or expected
        if spec is None:
            continue
        module_stem = PurePosixPath(file).stem if PurePosixPath(file).stem != "__init__" else PurePosixPath(file).parent.name
        for rel, tree in trees.items():
            local = top.get(rel, {}).get(short)
            if rel != file and isinstance(local, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue  # a different local definition shadows the shared one
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call):
                    continue
                func = call.func
                matches = (isinstance(func, ast.Name) and func.id == short) or (
                    isinstance(func, ast.Attribute) and func.attr == short
                    and isinstance(func.value, ast.Name) and func.value.id == module_stem)
                if matches:
                    for problem in _call_problems(call, spec):
                        issue(rel, call.lineno, f"call to {label} {problem}")
    return issues[:100]
