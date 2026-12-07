"""LangGraph node implementations.

Each node receives the full :class:`MigrationState` and returns a partial update.
Agents exchange validated JSON artifacts through the state; execution results
come only from real commands run by the :class:`~app.tools.executor.Executor`.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath

from app.agents.architecture import run_architecture
from app.agents.common import filter_runbook, safe_relpath, truncate, untrusted
from app.agents.discovery import fallback_runbook, run_discovery
from app.agents.doc_summary import build_doc_digest
from app.agents.manual_testing import build_manual_guide
from app.agents.migration import MigrationContext, migrate_file
from app.agents.planning import dependency_levels, normalize_plan, run_planning
from app.agents.remigration import batch_by_size, remigrate_files
from app.agents.repair import check_test_patch, propose_repair
from app.agents.root_cause import classify_failures
from app.agents.test_generation import generate_tests
from app.graph.iterations import detect_circle, group_failures, restore_snapshot, save_snapshot, score_of
from app.graph.state import JobContext, MigrationState
from app.jobs.store import atomic_write_text, utcnow
from app.llm.base import LLMError, TokenBudgetExceeded, splittable
from app.quality_gate import GateInput, evaluate
from app.reporting import (
    MANUAL_GUIDE_NAME,
    build_test_report,
    compare_tests,
    fallback_manual_guide,
    is_generated_test,
    render_architecture_md,
    render_dependency_md,
    render_manual_guide_md,
    render_migration_report_md,
    render_test_report_md,
    render_unresolved_md,
    report_json,
    suggest_fixes,
)
from app.schemas import REPAIRABLE_CATEGORIES, FailureClassification, PlanTask, Runbook, SharedContract, TestReport
from app.security import redact
from app.tools.diffing import manifest_dependency_diff, unified_diff_trees
from app.tools.executor import VENV_DIR_NAME, CommandResult, Executor
from app.tools.inventory import (
    CODE_LANGUAGES,
    build_inventory,
    extract_signatures,
    is_binary_file,
    is_test_path,
    read_text,
    sha256_file,
)
from app.tools.junit_parser import (
    REPORT_DIR,
    augment_test_command,
    collect_junit_results,
    prepare_pytest_isolation,
    totals_of,
)
from app.tools.packager import build_result_zip
from app.agents.contract_check import llm_contract_check
from app.tools.contract_check import check_python_contract
from app.tools.static_check import (
    StaticIssue,
    check_python_sources,
    compile_issue_from_output,
    entry_spec,
    import_issue_from_output,
    pyflakes_available,
    write_import_check,
)
from app.tools.pdf_text import chunk_text, extract_pdf_text, select_relevant_chunks
from app.tools.zip_safe import ExtractionLimits, safe_extract

logger = logging.getLogger(__name__)
MB = 1024 * 1024


# --------------------------------------------------------------------------- fs helpers
def _copy_writable(src: str, dst: str) -> str:
    shutil.copyfile(src, dst)
    return dst


def copy_tree_writable(src: Path, dst: Path) -> None:
    """Copy a tree without preserving read-only permission bits."""
    shutil.copytree(src, dst, dirs_exist_ok=True, copy_function=_copy_writable)


def make_read_only(root: Path) -> None:
    """Mark every file under ``root`` read-only (source immutability)."""
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            os.chmod(
                os.path.join(dirpath, name), stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH
            )


def _on_rm_error(func, path, _exc) -> None:  # noqa: ANN001
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def remove_tree(path: Path) -> None:
    """Remove a directory, including read-only files (Windows-safe)."""
    if not path.exists():
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_on_rm_error)
    else:  # pragma: no cover - Python 3.11
        shutil.rmtree(path, onerror=_on_rm_error)


def _write_target(target_root: Path, rel: str, content: str) -> Path:
    """Write text into the target tree after verifying the path stays inside it."""
    dest = (target_root / rel).resolve()
    if not dest.is_relative_to(target_root.resolve()):
        raise ValueError(f"refusing to write outside target: {rel}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content.encode("utf-8"))
    return dest


def _python_module_path(test_name: str) -> str | None:
    """``tests.test_app::test_x`` -> ``tests/test_app.py``."""
    module = test_name.split("::", 1)[0]
    if "::" not in test_name or not module:
        return None
    return "/".join(module.split(".")) + ".py"


class Nodes:
    """All graph nodes bound to one :class:`JobContext`."""

    def __init__(self, ctx: JobContext) -> None:
        self.ctx = ctx
        self.settings = ctx.settings

    # ------------------------------------------------------------------ execution helpers
    def _log_rel(self, path: Path | str) -> str:
        try:
            return (
                Path(path)
                .resolve()
                .relative_to(self.ctx.paths.logs.resolve())
                .as_posix()
            )
        except (ValueError, OSError):
            return ""

    def _record(self, result: CommandResult, phase: str) -> dict:
        return {
            "cmd": result.cmd,
            "exit_code": result.exit_code,
            "duration_s": result.duration_s,
            "phase": phase,
            "timed_out": result.timed_out,
            "log": self._log_rel(result.log_path) if result.log_path else "",
            "not_found": result.not_found,
        }

    def _step_failed(self, result: CommandResult, cmd: str) -> dict:
        return {"cmd": cmd, "exit_code": result.exit_code, "not_found": result.not_found,
                "timed_out": result.timed_out}

    def _run_runbook(self, executor: Executor, runbook: Runbook, label: str, static: dict | None = None) -> dict:
        """Run setup -> static check (optional) -> build -> test.

        Stops after the first failing setup/build step. When the static check finds issues,
        build and tests are skipped: those errors are cheaper to repair first.
        """
        logs = self.ctx.paths.logs / label
        commands: list[dict] = []
        rejected: list[dict] = []
        failed_step: dict | None = None
        incomplete = 0
        log_tail = ""
        build_ok = True

        prep = executor.prepare()
        if prep is not None:
            if prep.log_path:
                target_log = logs / "prepare_venv.log"
                target_log.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(prep.log_path, target_log)
                prep.log_path = str(target_log)
            commands.append(self._record(prep, f"{label}:prepare"))
            if not prep.ok:
                build_ok = False
                failed_step = self._step_failed(prep, prep.cmd)
                log_tail = prep.output_tail

        def run_section(section: str) -> None:
            nonlocal build_ok, failed_step, log_tail, incomplete
            for index, cmd in enumerate(getattr(runbook, section)):
                result = executor.run(cmd, log_path=logs / f"{section}_{index}.log")
                if result.rejected:
                    rejected.append({"cmd": cmd, "reason": result.reject_reason, "phase": f"{label}:{section}"})
                    incomplete += 1
                    continue
                commands.append(self._record(result, f"{label}:{section}"))
                if not result.ok:
                    build_ok = False
                    if result.not_found or result.timed_out:
                        incomplete += 1
                    failed_step = self._step_failed(result, cmd)
                    log_tail = result.output_tail
                    return

        if build_ok:
            run_section("setup")
        remove_tree(executor.workspace / REPORT_DIR)
        static_result = None
        if build_ok and static is not None:
            static_result, static_commands = self._static_check(executor, static, logs, label)
            commands += static_commands
            if not static_result["ok"]:
                log_tail = static_result["summary"]
        static_ok = static_result is None or static_result["ok"]
        if build_ok and static_ok:
            run_section("build")

        tests_executed = False
        test_commands_ok = True
        isolate = prepare_pytest_isolation(executor.workspace)
        (executor.workspace / REPORT_DIR).mkdir(parents=True, exist_ok=True)  # jest needs the dir to exist
        if build_ok and static_ok:
            for index, cmd in enumerate(runbook.test):
                full = augment_test_command(cmd, index, isolate_config=isolate, workspace=executor.workspace)
                result = executor.run(full, log_path=logs / f"test_{index}.log")
                if result.rejected:
                    rejected.append({"cmd": cmd, "reason": result.reject_reason, "phase": f"{label}:test"})
                    incomplete += 1
                    test_commands_ok = False
                    continue
                commands.append(self._record(result, f"{label}:test"))
                log_tail = result.output_tail
                if result.not_found or result.timed_out:
                    incomplete += 1
                    test_commands_ok = False
                    if failed_step is None:
                        failed_step = self._step_failed(result, cmd)
                    continue
                tests_executed = True
                if result.exit_code != 0:
                    test_commands_ok = False
        tests, junit_files = (
            collect_junit_results(executor.workspace, runbook.junit_globs) if build_ok and static_ok else ([], [])
        )
        test_dicts = [t.to_dict() for t in tests]
        return {
            "build_ok": build_ok,
            "static": static_result or {"ran": False, "ok": True},
            "tests_executed": tests_executed,
            "test_commands_ok": test_commands_ok,
            "tests": test_dicts,
            "totals": totals_of(test_dicts).model_dump(),
            "junit_files": junit_files,
            "commands": commands,
            "rejected": rejected,
            "incomplete": incomplete,
            "failed_step": failed_step,
            "log_tail": redact(log_tail[-self.settings.max_log_chars_for_llm :], *self.ctx.secrets),
        }

    def _static_check(self, executor: Executor, spec: dict, logs: Path, label: str) -> tuple[dict, list[dict]]:
        """Fast checks before tests, in order (each stage runs only if the previous found nothing):

        1. Python: syntax + undefined names (in-process, no execution).
        2. Any language: the runbook's ``static_check`` compile/typecheck commands.
        3. Contract: AST checker for Python, LLM check for other languages.
        4. Python: import smoke check of the per-project entry point (subprocess).
        """
        commands: list[dict] = []
        files = spec.get("files") or []
        python = spec.get("lang") == "python"
        issues = check_python_sources(executor.workspace, files) if python else []
        notes: list[str] = []
        if not issues:
            for index, cmd in enumerate(spec.get("commands") or []):
                result = executor.run(cmd, log_path=logs / f"static_{index}.log")
                if result.rejected:
                    notes.append(f"static command rejected: {cmd}")
                    continue
                commands.append(self._record(result, f"{label}:static"))
                if not result.ok:
                    issues.append(compile_issue_from_output(cmd, result.output_tail, files))
                    break
        contract = spec.get("contract") or {}
        if not issues and contract.get("items"):
            if python:
                issues += check_python_contract(executor.workspace, files, contract)
            else:
                issues += self._llm_contract_issues(spec, contract, notes)
        import_checked = False
        entry = spec.get("entry")
        if python and not issues and entry and spec.get("import_enabled", True):
            script = write_import_check(executor.workspace)
            result = executor.run(f"python {script} {entry} strict", timeout_s=self.settings.import_check_timeout_s,
                                  log_path=logs / "static_import.log")
            commands.append(self._record(result, f"{label}:static"))
            import_checked = True
            if not result.ok:
                issues.append(import_issue_from_output(result.output_tail, executor.workspace))
        summary = "\n".join(f"{i.file}:{i.line}: [{i.kind}] {i.message}" for i in issues)
        logs.mkdir(parents=True, exist_ok=True)
        header = (f"lang={spec.get('lang')} pyflakes={'yes' if python and pyflakes_available() else 'n/a'} "
                  f"commands={len(spec.get('commands') or [])} contract_items={len(contract.get('items') or [])} "
                  f"import_check={entry if import_checked else 'skipped'}")
        note_text = "".join(f"note: {n}\n" for n in notes)
        (logs / "static_check.log").write_text(f"{header}\n{note_text}{summary or 'no issues'}\n", encoding="utf-8")
        return {"ran": True, "ok": not issues, "issues": [i.to_dict() for i in issues[:200]],
                "issue_count": len(issues), "import_checked": import_checked, "entry": entry or "",
                "notes": notes, "summary": summary[:self.settings.max_log_chars_for_llm]}, commands

    def _llm_contract_issues(self, spec: dict, contract: dict, notes: list[str]) -> list[StaticIssue]:
        """LLM contract check for non-Python targets. A failed call is noted, never treated as a pass."""
        p = self.ctx.paths
        budget = self.settings.repair_whole_project_tokens * 4
        files: dict[str, str] = {}
        for rel in self._text_target_files(spec.get("files") or []):
            if is_test_path(rel):
                continue
            text = read_text(p.target / rel, 40_000)
            if sum(len(v) for v in files.values()) + len(text) > budget:
                text = extract_signatures(text)
            files[rel] = text
        try:
            mismatches = llm_contract_check(
                self.ctx.llm, migration_type=spec.get("migration_type", ""), target_stack=spec.get("target_stack", ""),
                contract=contract, files=files, target_files=spec.get("files") or [],
            )
        except TokenBudgetExceeded:
            raise
        except LLMError as exc:
            notes.append(f"LLM contract check unavailable: {redact(str(exc), *self.ctx.secrets)[:200]}")
            return []
        return [StaticIssue("contract", m.file, m.line, f"contract item '{m.item}': {m.problem}") for m in mismatches]

    def _make_executor(self, workspace: Path, python: bool) -> Executor:
        return self.ctx.executor_factory(workspace, python)

    # ------------------------------------------------------------------ 1. ingest
    def ingest(self, state: MigrationState) -> dict:
        """Safe-extract the ZIP (read-only source), hash files, extract and digest the PDF."""
        ctx, p, s = self.ctx, self.ctx.paths, self.settings
        limits = ExtractionLimits(
            max_total_bytes=s.max_uncompressed_mb * MB,
            max_entries=s.max_zip_entries,
            max_file_bytes=s.max_single_file_mb * MB,
        )
        remove_tree(p.source)
        extracted = safe_extract(p.project_zip, p.source, limits)
        if not extracted.files:
            raise ValueError("the project archive contains no usable files")
        hashes = {rel: sha256_file(p.source / rel) for rel in extracted.files}
        make_read_only(p.source)
        ctx.event(
            "ingest",
            f"extracted {len(extracted.files)} files ({extracted.total_bytes} bytes), skipped {len(extracted.skipped)}",
        )

        text = extract_pdf_text(p.tech_pdf) if p.tech_pdf.is_file() else ""  # the document is optional
        chunks = chunk_text(text, s.doc_chunk_chars)
        ctx.doc_chunks = chunks
        atomic_write_text(p.doc_chunks, json.dumps(chunks))
        limitations = list(state.get("limitations") or [])
        if not p.tech_pdf.is_file():
            limitations.append("No technical document was provided; migration ran without document guidance.")
        elif not text.strip():
            limitations.append(
                "The technical document has no extractable text (scanned PDF?); migration ran without document guidance."
            )
        digest, summarised = build_doc_digest(
            ctx.llm,
            migration_type=state["migration_type"],
            chunks=chunks,
            threshold_chars=s.doc_summary_threshold_chars,
            max_chunks=s.doc_summary_max_chunks,
        )
        if summarised and len(chunks) > s.doc_summary_max_chunks:
            limitations.append(
                f"Only the first {s.doc_summary_max_chunks} of {len(chunks)} document chunks were summarised; later chunks are used only via excerpt retrieval."
            )
        return {
            "ingest_info": {
                "files": len(extracted.files),
                "skipped": extracted.skipped[:500],
                "total_bytes": extracted.total_bytes,
                "stripped_root": extracted.stripped_root,
                "hashes": hashes,
                "doc_chars": len(text),
                "doc_chunks": len(chunks),
                "doc_summarised": summarised,
            },
            "doc_digest": digest,
            "limitations": limitations,
        }

    # ------------------------------------------------------------------ 2. discovery
    def discovery(self, state: MigrationState) -> dict:
        """Deterministic inventory, then LLM confirmation of the stack and a source runbook."""
        p = self.ctx.paths
        inventory = build_inventory(p.source)
        inv = inventory.to_dict()
        manifests = {m: read_text(p.source / m, 8000) for m in inventory.manifests[:15]}
        readme = next(
            (
                read_text(p.source / f.path, 4000)
                for f in inventory.files
                if PurePosixPath(f.path).name.lower().startswith("readme")
                and "/" not in f.path
                and not f.is_binary
            ),
            "",
        )
        result = run_discovery(
            self.ctx.llm,
            migration_type=state["migration_type"],
            user_source_stack=state.get("user_source_stack", ""),
            inventory=inv,
            manifests=manifests,
            readme=readme,
        )
        runbook, rejected = filter_runbook(result.runbook, "source")
        limitations = list(state.get("limitations") or [])
        if not runbook.test:
            fallback, rejected_fb = filter_runbook(fallback_runbook(inv), "source")
            rejected += rejected_fb
            if fallback.test:
                runbook = Runbook(
                    setup=runbook.setup or fallback.setup,
                    build=runbook.build,
                    test=fallback.test,
                    junit_globs=runbook.junit_globs,
                )
                limitations.append(
                    "The model proposed no usable source test command; a deterministic default was used."
                )
        self.ctx.event(
            "discovery",
            f"languages={inv['languages']} tests={len(inv['test_files'])} runbook_tests={runbook.test}",
        )
        return {
            "inventory": inv,
            "discovery_result": result.model_dump(),
            "source_runbook": runbook.model_dump(),
            "source_stack": state.get("user_source_stack") or result.source_stack,
            "rejected_commands": list(state.get("rejected_commands") or []) + rejected,
            "limitations": limitations,
        }

    # ------------------------------------------------------------------ 3. baseline
    def baseline(self, state: MigrationState) -> dict:
        """Run the source runbook on a writable copy of the source. Never fabricates results."""
        p = self.ctx.paths
        runbook = Runbook(**state["source_runbook"])
        commands = list(state.get("commands_executed") or [])
        rejected = list(state.get("rejected_commands") or [])
        if not runbook.test:
            baseline = {
                "available": False,
                "reason": "No test command could be determined for the source project.",
                "tests": [],
                "totals": {},
            }
            return {"baseline_run": baseline}
        remove_tree(p.baseline)
        copy_tree_writable(p.source, p.baseline)
        executor = self._make_executor(
            p.baseline, bool(state["inventory"].get("is_python"))
        )
        run = self._run_runbook(executor, runbook, "baseline")
        commands += run["commands"]
        rejected += run["rejected"]
        available, reason = self._baseline_availability(run)
        baseline = {
            "available": available,
            "reason": reason,
            "tests": run["tests"] if available else [],
            "totals": run["totals"] if available else {},
            "junit_files": run["junit_files"],
            "build_ok": run["build_ok"],
            "log_tail": run["log_tail"][-4000:],
        }
        self.ctx.event(
            "baseline", f"available={available} totals={run['totals']} {reason}"
        )
        return {
            "baseline_run": baseline,
            "commands_executed": commands,
            "rejected_commands": rejected,
        }

    @staticmethod
    def _baseline_availability(run: dict) -> tuple[bool, str]:
        step = run.get("failed_step")
        if not run["build_ok"]:
            if step and step.get("not_found"):
                return False, f"Required executable not found for `{step['cmd']}`."
            if step and step.get("timed_out"):
                return False, f"`{step['cmd']}` timed out."
            return (
                False,
                f"Source setup/build failed at `{step['cmd'] if step else '?'}` (exit {step.get('exit_code') if step else '?'}).",
            )
        if not run["tests_executed"]:
            detail = f" (`{step['cmd']}`)" if step else ""
            return False, f"The source test command could not be executed{detail}."
        if not run["tests"]:
            if not run["test_commands_ok"]:
                return (
                    False,
                    "The source test command failed without producing per-test results.",
                )
            return (
                True,
                "Source tests ran (exit code 0) but produced no per-test results.",
            )
        return True, f"Source tests executed: {run['totals']}."

    # ------------------------------------------------------------------ 4. architecture
    def architecture(self, state: MigrationState) -> dict:
        """Source/target blueprints and risks, guided by the technical document."""
        p = self.ctx.paths
        inv = state["inventory"]
        files = [
            f
            for f in inv["files"]
            if not f["is_binary"] and f["language"] in CODE_LANGUAGES
        ]
        entry = set(inv.get("entry_points") or [])
        files.sort(key=lambda f: (f["path"] not in entry, f["is_test"], f["path"]))
        outlines = {
            f["path"]: extract_signatures(read_text(p.source / f["path"], 200_000))
            for f in files[:40]
        }
        for manifest in inv.get("manifests", [])[:5]:
            outlines[manifest] = read_text(p.source / manifest, 3000)
        result = run_architecture(
            self.ctx.llm,
            migration_type=state["migration_type"],
            source_stack=state.get("source_stack", ""),
            target_stack=state.get("user_target_stack", ""),
            discovery=state.get("discovery_result", {}),
            file_outlines=outlines,
            doc_digest=state.get("doc_digest", ""),
        )
        target_stack = state.get("user_target_stack") or result.target_stack
        self.ctx.event(
            "architecture", f"target_stack={target_stack} risks={len(result.risks)}"
        )
        return {
            "architecture_result": result.model_dump(),
            "target_stack": target_stack,
        }

    # ------------------------------------------------------------------ 5. planning
    def planning(self, state: MigrationState) -> dict:
        """Task graph + target runbook, normalised deterministically."""
        inv = state["inventory"]
        result = run_planning(
            self.ctx.llm,
            migration_type=state["migration_type"],
            source_stack=state.get("source_stack", ""),
            target_stack=state.get("target_stack", ""),
            architecture=state.get("architecture_result", {}),
            files=inv["files"],
            doc_digest=state.get("doc_digest", ""),
        )
        plan, notes = normalize_plan(
            result,
            [f["path"] for f in inv["files"]],
            {f["path"] for f in inv["files"] if f["is_binary"]},
        )
        runbook, rejected = filter_runbook(plan.target_runbook, "target")
        limitations = list(state.get("limitations") or [])
        if not runbook.test:
            source_tests = Runbook(**state["source_runbook"]).test
            if source_tests:
                runbook = runbook.model_copy(update={"test": source_tests})
                limitations.append(
                    "The plan had no usable target test command; the source test command was reused."
                )
            else:
                limitations.append(
                    "No test command is available for the target project."
                )
        if plan.shared_interfaces.is_empty():
            limitations.append(
                "Planning produced no shared-interfaces contract; files were migrated without a binding cross-file contract."
            )
        plan_dict = plan.model_dump()
        plan_dict["target_runbook"] = runbook.model_dump()
        plan_dict["normalization_notes"] = notes
        contract = plan.shared_interfaces
        self.ctx.event(
            "planning",
            f"{len(plan.tasks)} tasks; target runbook tests={runbook.test}; {len(notes)} plan corrections; "
            f"contract: entry={contract.entry_point or '-'} items={len(contract.items)} "
            f"({', '.join(sorted({i.kind for i in contract.items})) or 'none'})",
        )
        return {
            "plan": plan_dict,
            "rejected_commands": list(state.get("rejected_commands") or []) + rejected,
            "limitations": limitations,
        }

    # ------------------------------------------------------------------ 6. migration
    def _migrate_task(
        self, task: PlanTask, mctx: MigrationContext, target_by_id: dict[str, str]
    ) -> dict:
        p, s = self.ctx.paths, self.settings
        record = {
            "task_id": task.id,
            "action": task.action,
            "source_path": task.source_path,
            "target_path": task.target_path,
            "status": "",
            "rationale": "",
            "error": "",
        }
        src = p.source / task.source_path if task.source_path else None
        if task.action == "delete":
            record["status"] = "deleted"
            return record
        if task.action == "copy_unchanged":
            dest = p.target / task.target_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            record["status"] = "copied"
            return record
        source_content = read_text(src) if src else ""
        deps: dict[str, str] = {}
        for dep_id in task.depends_on:
            dep_path = target_by_id.get(dep_id)
            dep_file = p.target / dep_path if dep_path else None
            if dep_file and dep_file.is_file() and not is_binary_file(dep_file):
                deps[dep_path] = extract_signatures(read_text(dep_file, 200_000))
        query = " ".join(
            [
                task.description,
                task.target_path,
                *task.acceptance_criteria,
                source_content[:3000],
            ]
        )
        excerpts = select_relevant_chunks(
            self.ctx.doc_chunks, query, k=s.doc_excerpt_chunks
        )
        try:
            result = migrate_file(
                self.ctx.llm,
                task=task,
                context=mctx,
                source_content=source_content,
                dependency_outlines=deps,
                doc_excerpts=excerpts,
                max_chars=s.max_file_chars_per_call,
                on_split=lambda message: self.ctx.event("migration", message, "warning"),
            )
        except TokenBudgetExceeded:
            raise
        except LLMError as exc:
            record.update(
                status="failed", error=redact(str(exc), *self.ctx.secrets)[:1000]
            )
            if src:
                dest = p.target / task.target_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
                record["error"] += " (source copied unchanged)"
            return record
        _write_target(p.target, task.target_path, result.content)
        record.update(status="migrated", rationale=result.rationale)
        if task.source_path and is_test_path(task.source_path):
            ok, why = check_test_patch(source_content, result.content)
            record["test_integrity"] = "ok" if ok else why
        return record

    def migration(self, state: MigrationState) -> dict:
        """Run plan tasks level by level (leaf modules first), concurrently within a level."""
        p = self.ctx.paths
        p.target.mkdir(parents=True, exist_ok=True)
        plan = state["plan"]
        tasks = [PlanTask(**t) for t in plan["tasks"]]
        target_by_id = {t.id: t.target_path for t in tasks if t.target_path}
        arch = state.get("architecture_result") or {}
        mctx = MigrationContext(
            migration_type=state["migration_type"],
            source_stack=state.get("source_stack", ""),
            target_stack=state.get("target_stack", ""),
            target_blueprint=arch.get("target_blueprint") or {},
            contract=self._contract(state),
        )
        records: list[dict] = []
        levels = dependency_levels(tasks)
        with ThreadPoolExecutor(
            max_workers=max(1, self.settings.migration_concurrency)
        ) as pool:
            for index, level in enumerate(levels):
                records += list(
                    pool.map(lambda t: self._migrate_task(t, mctx, target_by_id), level)
                )
                self.ctx.event(
                    "migration",
                    f"level {index + 1}/{len(levels)} done ({len(level)} tasks)",
                )
        limitations = list(state.get("limitations") or [])
        test_mods = list(state.get("test_modifications") or [])
        for rec in records:
            if rec["status"] == "failed":
                limitations.append(
                    f"{rec['source_path']} could not be migrated: {rec['error']}"
                )
            if (
                rec["status"] == "migrated"
                and rec["source_path"]
                and is_test_path(rec["source_path"])
            ):
                test_mods.append(
                    {
                        "path": rec["target_path"],
                        "phase": "migration",
                        "reason": rec.get("rationale")
                        or "test harness migrated to the target stack",
                    }
                )
                if rec.get("test_integrity") not in (None, "ok"):
                    limitations.append(
                        f"Migrated test {rec['target_path']} may have lost coverage: {rec['test_integrity']}"
                    )
        target_files = sorted(
            {
                r["target_path"]
                for r in records
                if r["status"] in ("migrated", "copied", "failed") and r["target_path"]
            }
        )
        migrated = sum(1 for r in records if r["status"] == "migrated")
        self.ctx.event(
            "migration",
            f"{migrated} migrated, {sum(r['status'] == 'copied' for r in records)} copied, "
            f"{sum(r['status'] == 'failed' for r in records)} failed",
        )
        return {
            "migration_records": records,
            "target_files": target_files,
            "limitations": limitations,
            "test_modifications": test_mods,
        }

    # ------------------------------------------------------------------ 7. test generation
    def test_generation(self, state: MigrationState) -> dict:
        """Generate target tests when the project has fewer than ``min_existing_test_files`` test files."""
        p = self.ctx.paths
        target_files = list(state.get("target_files") or [])
        existing = [
            f
            for f in target_files
            if is_test_path(f) and PurePosixPath(f).name != "conftest.py"
        ]
        if len(existing) >= self.settings.min_existing_test_files:
            self.ctx.event(
                "test_generation", f"skipped: {len(existing)} existing test file(s)"
            )
            return {"generated_tests": []}
        inv = state["inventory"]
        src_out = {
            f["path"]: extract_signatures(read_text(p.source / f["path"], 200_000))
            for f in inv["files"]
            if not f["is_binary"]
            and f["language"] in CODE_LANGUAGES
            and not f["is_test"]
        }
        tgt_out = {
            f: extract_signatures(read_text(p.target / f, 200_000))
            for f in target_files
            if (p.target / f).is_file()
            and not is_binary_file(p.target / f)
            and PurePosixPath(f).suffix
            in {".py", ".js", ".ts", ".java", ".kt", ".go", ".cs", ".rs", ".rb", ".php"}
        }
        limitations = list(state.get("limitations") or [])
        try:
            result = generate_tests(
                self.ctx.llm,
                migration_type=state["migration_type"],
                source_stack=state.get("source_stack", ""),
                target_stack=state.get("target_stack", ""),
                test_commands=state["plan"]["target_runbook"]["test"],
                existing_tests=existing,
                source_outlines=dict(list(src_out.items())[:40]),
                target_outlines=dict(list(tgt_out.items())[:40]),
            )
        except TokenBudgetExceeded:
            raise
        except LLMError as exc:
            limitations.append(
                f"Test generation failed: {redact(str(exc), *self.ctx.secrets)[:500]}"
            )
            return {"generated_tests": [], "limitations": limitations}
        generated: list[str] = []
        for file in result.files:
            rel = safe_relpath(file.path)
            if rel is None:
                limitations.append(
                    f"Generated test with unsafe path {file.path!r} was discarded."
                )
                continue
            if rel in target_files or (p.target / rel).exists():
                path = PurePosixPath(rel)
                rel = str(path.with_name(f"{path.stem}_generated{path.suffix}"))
            _write_target(p.target, rel, file.content)
            generated.append(rel)
        if generated:
            limitations.append(
                f"{len(generated)} test file(s) were generated because the project had few tests; "
                "generated tests are marked in the report."
            )
        self.ctx.event("test_generation", f"generated {len(generated)} test file(s)")
        return {
            "generated_tests": generated,
            "target_files": sorted(set(target_files) | set(generated)),
            "limitations": limitations,
        }

    # ------------------------------------------------------------------ 8. build & test
    @staticmethod
    def _contract(state: MigrationState) -> dict:
        return (state.get("plan") or {}).get("shared_interfaces") or SharedContract().model_dump()

    def _static_spec(self, state: MigrationState, target_files: list[str], runbook: Runbook) -> dict | None:
        """Decide what the static check covers for THIS project.

        * Python targets: built-in syntax/undefined-name checks, the AST contract checker and the
          import check of the per-project entry point (see ``entry_spec``), plus any runbook
          ``static_check`` commands.
        * Other languages: the runbook's ``static_check`` compile/typecheck commands (proposed by the
          planner for this project) and the LLM contract check.
        """
        if not self.settings.static_check:
            return None
        contract = self._contract(state)
        common = {"files": target_files, "commands": list(runbook.static_check), "contract": contract,
                  "migration_type": state.get("migration_type", ""), "target_stack": state.get("target_stack", "")}
        if any(f.endswith(".py") for f in target_files):
            entry = entry_spec(contract.get("entry_point", ""), target_files)
            reliability = state.get("import_check") or {}
            return {**common, "lang": "python", "entry": entry, "import_enabled": reliability.get("enabled", True)}
        if runbook.static_check or contract.get("items"):
            return {**common, "lang": "other", "entry": None}
        return None

    def _import_check_reliability(self, state: MigrationState, entry: str | None) -> dict:
        """Run the same import check (non-strict) on the ORIGINAL project once. If it fails there too,
        it says nothing about the migration (environment-dependent), so it is disabled."""
        p = self.ctx.paths
        baseline = state.get("baseline_run") or {}
        if not entry:
            return {"enabled": False, "reason": "no entry module could be determined"}
        if not baseline.get("available") or not p.baseline.exists():
            return {"enabled": True, "reason": "baseline unavailable; import check not cross-validated"}
        executor = self._make_executor(p.baseline, True)
        executor.prepare()
        script = write_import_check(p.baseline)
        module = entry.split(":", 1)[0]
        factory = entry.split(":", 1)[1] if ":" in entry else ""
        result = executor.run(f"python {script} {module}{':' + factory if factory else ''} lenient",
                              timeout_s=self.settings.import_check_timeout_s,
                              log_path=p.logs / "baseline" / "static_import.log")
        if result.ok:
            return {"enabled": True, "reason": f"import of {entry} works on the original project"}
        return {"enabled": False,
                "reason": f"importing {entry} fails on the ORIGINAL project too, so the import check was disabled"}

    def build_and_test(self, state: MigrationState) -> dict:
        """Run setup, the static check and the target runbook; score, snapshot and roll back if worse."""
        p = self.ctx.paths
        iteration = int(state.get("repair_iteration") or 0)
        kind = state.get("next_kind") or "initial"
        runbook = Runbook(**state["plan"]["target_runbook"])
        target_files = list(state.get("target_files") or [])
        limitations = list(state.get("limitations") or [])
        is_python = any(f.endswith(".py") for f in target_files) or any(
            PurePosixPath(f).name in ("requirements.txt", "pyproject.toml", "setup.py") for f in target_files)
        update: dict = {}
        static = self._static_spec(state, target_files, runbook)
        if static is not None and static["lang"] == "python" and state.get("import_check") is None:
            reliability = self._import_check_reliability(state, static["entry"])
            update["import_check"] = reliability
            static["import_enabled"] = reliability["enabled"]
            if not reliability["enabled"]:
                limitations.append(f"Static import check disabled: {reliability['reason']}.")
        executor = self._make_executor(p.target, is_python)
        run = self._run_runbook(executor, runbook, f"target_iter{iteration}", static=static)
        run["iteration"] = iteration
        run["failures"] = self._failures(run, state.get("baseline_run") or {})
        run["groups"] = group_failures(run["failures"])
        score = score_of(run)

        tokens_total = self.ctx.llm.usage.total
        iterations = list(state.get("iterations") or [])
        tokens_used = tokens_total - (iterations[-1]["tokens_cumulative"] if iterations else 0)
        snapshot = p.work / "snapshots" / f"iter{iteration}"
        save_snapshot(p.target, target_files, snapshot, {"iteration": iteration, "score": score})

        best = state.get("best")
        effective_run, rolled_back, note = run, False, ""
        repair_records = [dict(r) for r in state.get("repair_iterations") or []]
        if best and score < best["score"]:
            target_files = restore_snapshot(p.target, Path(best["snapshot"]), target_files)
            effective_run, rolled_back = best["run"], True
            note = f"score {score} is worse than best {best['score']} (iteration {best['iteration']}); rolled back"
            if repair_records:
                repair_records[-1]["rolled_back"] = True
                repair_records[-1].setdefault("notes", []).append(note)
            self.ctx.event("build_and_test", f"iteration {iteration}: {note}", "warning")
        else:
            best = {"iteration": iteration, "score": score, "snapshot": str(snapshot), "run": run,
                    "target_files": target_files}
        totals = run["totals"]
        static_info = run.get("static") or {}
        iterations.append({
            "iteration": iteration, "kind": kind, "build_ok": run["build_ok"], "static_ok": bool(static_info.get("ok", True)),
            "static_issues": int(static_info.get("issue_count", 0)), "passed": totals["passed"], "failed": totals["failed"],
            "errors": totals["errors"], "total": totals["total"], "error_groups": len(run["groups"]),
            "tokens_used": tokens_used, "tokens_cumulative": tokens_total, "rolled_back": rolled_back, "note": note,
        })
        history = list(state.get("history") or [])
        history.append({"iteration": iteration, "signatures": [g["signature"] for g in run["groups"]], "score": score})
        runs = list(state.get("target_runs") or [])
        runs.append({"iteration": iteration, "build_ok": run["build_ok"], "totals": totals,
                     "failures": len(run["failures"]), "score": score, "rolled_back": rolled_back})
        self.ctx.event(
            "build_and_test",
            f"iteration {iteration} ({kind}): static_ok={static_info.get('ok', True)} build_ok={run['build_ok']} "
            f"passed={totals['passed']}/{totals['total']} groups={len(run['groups'])} tokens={tokens_used}",
        )
        update.update({
            "target_run": effective_run, "target_runs": runs, "iterations": iterations, "history": history,
            "best": best, "target_files": sorted(target_files), "repair_iterations": repair_records,
            "limitations": limitations,
            "commands_executed": list(state.get("commands_executed") or []) + run["commands"],
            "rejected_commands": list(state.get("rejected_commands") or []) + run["rejected"],
        })
        return update

    @staticmethod
    def _failures(run: dict, baseline: dict) -> list[dict]:
        base = {t["name"]: t["outcome"] for t in baseline.get("tests") or []} if baseline.get("available") else {}
        if not run["build_ok"]:
            step = run.get("failed_step") or {}
            return [{"name": "build", "outcome": "error", "baseline_result": "not_run",
                     "message": f"setup/build step failed: {step.get('cmd')} (exit {step.get('exit_code')})"}]
        static = run.get("static") or {}
        if not static.get("ok", True):
            return [{"name": f"static:{i['kind']}:{i['file']}:{i['line']}", "outcome": "error", "baseline_result": "not_run",
                     # location lives in the name, so the same message in several places is ONE group
                     "message": f"[{i['kind']}] {i['message']}", "category": "migration_defect",
                     "files": [i["file"]] if i["file"] else []}
                    for i in static.get("issues", [])]
        failures = []
        for t in run["tests"]:
            if t["outcome"] in ("failed", "error"):
                module = _python_module_path(t["name"])
                failures.append({"name": t["name"], "outcome": t["outcome"], "message": t.get("message", ""),
                                 "baseline_result": base.get(t["name"], "not_run"), "files": [module] if module else []})
        if not run["tests"] and run["tests_executed"] and not run["test_commands_ok"]:
            failures.append({"name": "test_command", "outcome": "error", "baseline_result": "not_run",
                             "message": "test command exited non-zero without per-test results"})
        if run["tests"]:
            present = {t["name"] for t in run["tests"]}
            failures += [{"name": n, "outcome": "missing", "baseline_result": o,
                          "message": "test exists in the source baseline but was not found in target results"}
                         for n, o in base.items() if n not in present]
        return failures

    def can_repair(self, state: MigrationState) -> bool:
        """Repair only while failures remain and iteration/token/time budgets allow."""
        run = state.get("target_run") or {}
        return (bool(run.get("failures"))
                and int(state.get("repair_iteration") or 0) < int(state.get("max_repair_iterations") or 0)
                and not self.ctx.llm.budget_exhausted() and self.ctx.time_budget_left()
                and not self.ctx.llm.unavailable_reason)  # no model: repair rounds could only change nothing

    def _modified_unchanged_files(self, state: MigrationState) -> list[str]:
        """copy_unchanged files whose final content differs from the original source."""
        p = self.ctx.paths
        protected = self._protected_files(state)
        changed = []
        for record in state.get("migration_records") or []:
            rel, src_rel = record.get("target_path"), record.get("source_path")
            if rel not in protected or not src_rel:
                continue
            src, dest = p.source / src_rel, p.target / rel
            if src.is_file() and (not dest.is_file() or dest.read_bytes() != src.read_bytes()):
                changed.append(rel)
        return sorted(changed)

    def _llm_problem_note(self, state: MigrationState) -> str:
        """Explain files left unmigrated and repairs skipped because the AI model failed ("" if none)."""
        failed = [r.get("target_path") or r.get("source_path") or "?" for r in state.get("migration_records") or []
                  if r.get("status") == "failed"]
        reason = self.ctx.llm.unavailable_reason
        if not failed and not reason:
            return ""
        parts = []
        if reason:
            parts.append(f"The AI model became unavailable ({reason[:240]})")
        if failed:
            names = ", ".join(failed[:8]) + (" ..." if len(failed) > 8 else "")
            parts.append(f"{len(failed)} file(s) could not be migrated and keep their original code: {names}")
        if reason and (state.get("target_run") or {}).get("failures"):
            parts.append("repair was skipped because the model could not be reached")
        return "; ".join(parts) + "."

    def should_remigrate(self, state: MigrationState) -> bool:
        """Circle detected and the one-time re-migration has not been used yet."""
        return bool(state.get("circle_reason")) and not state.get("remigrated")

    # ------------------------------------------------------------------ 9. root cause
    def root_cause(self, state: MigrationState) -> dict:
        """Classify failure GROUPS (static issues and baseline evidence first, then the model);
        detect whether the repair loop is going in circles."""
        run = state["target_run"]
        groups = run.get("groups") or group_failures(run["failures"])
        generated = list(state.get("generated_tests") or [])
        groups = [{**g, "generated_only": self._generated_only(g, generated)} for g in groups]
        items = classify_failures(
            self.ctx.llm, migration_type=state["migration_type"], source_stack=state.get("source_stack", ""),
            target_stack=state.get("target_stack", ""), failures=groups,
            target_files=state.get("target_files") or [], log_tail=run.get("log_tail", ""),
            generated_context=self._generated_context(state, groups),
        )
        counts: dict[str, int] = {}
        for item in items:
            counts[item.category] = counts.get(item.category, 0) + 1
        circle = None if state.get("remigrated") else detect_circle(state.get("history") or [])
        self.ctx.event("root_cause", f"{len(groups)} error group(s) for {len(run['failures'])} failure(s): {counts}"
                       + (f"; going in circles: {circle}" if circle else ""))
        return {"root_causes": [i.model_dump() for i in items], "circle_reason": circle or ""}

    @staticmethod
    def _generated_only(group: dict, generated: list[str]) -> bool:
        """True when every test in a failure group comes from a generated test file."""
        tests = group.get("tests") or []
        return bool(generated) and not group.get("category") and bool(tests) and all(
            is_generated_test(t, generated) for t in tests)

    def _generated_context(self, state: MigrationState, groups: list[dict], limit: int = 40_000) -> str:
        """Failing generated test files plus the original (non-test) source, for judging ``test_defect``."""
        if not any(g.get("generated_only") for g in groups):
            return ""
        p = self.ctx.paths
        parts: list[str] = []
        for rel in state.get("generated_tests") or []:
            if (p.target / rel).is_file():
                parts.append(untrusted(f"generated_test:{rel}", truncate(read_text(p.target / rel), 15_000)))
        used = sum(len(x) for x in parts)
        for record in state.get("migration_records") or []:
            src_rel = record.get("source_path") or ""
            src = p.source / src_rel if src_rel else None
            if not src or not src.is_file() or is_test_path(src_rel) or is_binary_file(src):
                continue
            block = untrusted(f"original_source:{src_rel}", truncate(read_text(src), 12_000))
            if used + len(block) > limit:
                break
            parts.append(block)
            used += len(block)
        return "\n\n".join(parts)

    @staticmethod
    def _protected_files(state: MigrationState) -> set[str]:
        """Text files the plan copied unchanged from the source; repair must not edit them on generated-test evidence."""
        return {m["target_path"] for m in state.get("migration_records") or []
                if m.get("action") == "copy_unchanged" and m.get("status") == "copied" and m.get("target_path")}

    # ------------------------------------------------------------------ 10. repair
    _REPAIR_SUFFIXES = {".py", ".js", ".ts", ".java", ".go", ".cs", ".kt", ".rs", ".txt", ".toml", ".json", ".xml",
                        ".cfg", ".ini", ".yaml", ".yml"}

    def _text_target_files(self, target_files: list[str]) -> list[str]:
        p = self.ctx.paths
        return [f for f in target_files if (p.target / f).is_file() and not is_binary_file(p.target / f)
                and PurePosixPath(f).suffix in self._REPAIR_SUFFIXES]

    def _apply_patches(self, patches, record: dict, target_files: list[str], generated: set[str],
                       test_mods: list[dict], phase: str, protected: set[str] | frozenset[str] = frozenset()) -> None:
        """Apply full-content patches with path safety and test-integrity checks.

        Patches to ``protected`` files (planned ``copy_unchanged``) are rejected: the caller passes
        them only when nothing but generated tests points at those files.
        """
        p = self.ctx.paths
        for patch in patches:
            rel = safe_relpath(patch.path)
            if rel is None:
                record["rejected_patches"].append(f"{patch.path}: unsafe path")
                continue
            if rel in protected:
                record["rejected_patches"].append(
                    f"{rel}: planned unchanged (copy_unchanged) and only generated tests fail; the original file is kept")
                continue
            dest = p.target / rel
            if dest.is_file() and is_binary_file(dest):
                record["rejected_patches"].append(f"{rel}: binary file")
                continue
            old = read_text(dest) if dest.is_file() else ""
            is_test = is_test_path(rel) or rel in generated
            if is_test and dest.is_file():
                ok, why = check_test_patch(old, patch.content)
                if not ok:
                    record["rejected_patches"].append(f"{rel}: {why}")
                    continue
            if old == patch.content:
                continue
            _write_target(p.target, rel, patch.content)
            record["files_changed"].append(rel)
            if rel not in target_files:
                target_files.append(rel)
            if is_test:
                test_mods.append({"path": rel, "phase": phase, "reason": patch.rationale or "test harness fix"})

    def repair(self, state: MigrationState) -> dict:
        """Scoped or whole-project, multi-file, integrity-checked patches for ``migration_defect`` groups,
        and corrections of generated tests classified as ``test_defect``."""
        p = self.ctx.paths
        iteration = int(state.get("repair_iteration") or 0) + 1
        run = state["target_run"]
        groups = run.get("groups") or []
        items = [FailureClassification(**c) for c in state.get("root_causes") or [] if c["category"] in REPAIRABLE_CATEGORIES]
        target_files = list(state.get("target_files") or [])
        generated = set(state.get("generated_tests") or [])
        # Files planned unchanged may only be edited when real evidence (an original test, the build or
        # the static check) points at them, never to satisfy generated tests alone.
        group_by_name = {g["name"]: g for g in groups}
        protected_editable = any(
            i.category == "migration_defect" and not self._generated_only(group_by_name.get(i.test_name, {}), sorted(generated))
            for i in items)
        protected = set() if protected_editable else self._protected_files(state)
        src_by_target = {m["target_path"]: m["source_path"]
                         for m in state.get("migration_records") or [] if m.get("source_path")}
        text_files = self._text_target_files(target_files)
        total_chars = sum((p.target / f).stat().st_size for f in text_files)
        whole_project = total_chars // 4 <= self.settings.repair_whole_project_tokens
        if whole_project:
            candidates = text_files
        else:
            by_name = {g["name"]: g for g in groups}
            candidates = []
            for item in items:
                candidates += item.suspected_files + list(by_name.get(item.test_name, {}).get("files") or [])
            if not any(not is_test_path(c) for c in candidates):
                candidates += [f for f in text_files if not is_test_path(f)]
            candidates = list(dict.fromkeys(c for c in candidates if c in text_files))[:12]
        files = {c: read_text(p.target / c, 80_000) for c in candidates}
        source_budget = self.settings.repair_whole_project_tokens * 4
        sources: dict[str, str] = {}
        for c in candidates:
            src = p.source / src_by_target[c] if c in src_by_target else None
            if src and src.is_file() and not is_binary_file(src):
                text = read_text(src, 40_000)
                if sum(len(v) for v in sources.values()) + len(text) > source_budget:
                    break
                sources[c] = text
        record = {"iteration": iteration, "kind": "repair",
                  "failures_addressed": [f"{i.test_name}" for i in items], "files_changed": [],
                  "rejected_patches": [], "notes": [f"{'whole project' if whole_project else 'scoped'}: {len(files)} file(s) shown"]}
        limitations = list(state.get("limitations") or [])
        test_mods = list(state.get("test_modifications") or [])
        try:
            result = propose_repair(
                self.ctx.llm, migration_type=state["migration_type"], source_stack=state.get("source_stack", ""),
                target_stack=state.get("target_stack", ""), iteration=iteration, items=items, groups=groups,
                contract=self._contract(state), target_files=files, source_files=sources,
                log_tail=run.get("log_tail", ""), previous=state.get("repair_iterations") or [],
                whole_project=whole_project, protected_files=sorted(self._protected_files(state) & set(files)),
                protected_editable=protected_editable,
            )
        except TokenBudgetExceeded:
            limitations.append("Token budget exhausted during repair.")
            record["notes"].append("token budget exhausted")
            result = None
        except LLMError as exc:
            record["notes"].append(f"repair call failed: {redact(str(exc), *self.ctx.secrets)[:300]}")
            result = None
        if result:
            self._apply_patches(result.patches, record, target_files, generated, test_mods, f"repair#{iteration}",
                                protected=protected)
            record["notes"] += result.notes[:10]
            if any(i.category == "test_defect" for i in items):
                record["notes"].append("test_defect: generated test(s) judged wrong against the original source; "
                                       "only generated tests may be corrected for them")
        self.ctx.event("repair", f"iteration {iteration}: {len(items)} root cause(s); changed {record['files_changed']}; "
                                 f"rejected {len(record['rejected_patches'])}")
        return {"repair_iteration": iteration, "next_kind": "repair",
                "repair_iterations": list(state.get("repair_iterations") or []) + [record],
                "target_files": sorted(target_files), "test_modifications": test_mods, "limitations": limitations}

    # ------------------------------------------------------------------ 10b. re-migration
    def remigrate(self, state: MigrationState) -> dict:
        """One-time, whole-project re-migration of the files involved, following the shared contract."""
        p = self.ctx.paths
        iteration = int(state.get("repair_iteration") or 0) + 1
        run = state["target_run"]
        target_files = list(state.get("target_files") or [])
        generated = set(state.get("generated_tests") or [])
        text_files = set(self._text_target_files(target_files))
        src_by_target = {m["target_path"]: m["source_path"]
                         for m in state.get("migration_records") or [] if m.get("source_path")}
        involved: list[str] = []
        for cause in state.get("root_causes") or []:
            if cause["category"] == "migration_defect":
                involved += cause.get("suspected_files") or []
        for group in run.get("groups") or []:
            involved += group.get("files") or []
        for rep in state.get("repair_iterations") or []:
            involved += rep.get("files_changed") or []
        involved = [f for f in dict.fromkeys(involved) if f in text_files and not is_test_path(f)]
        protected = self._protected_files(state)
        restored = self._restore_protected(state, protected)
        involved = [f for f in involved if f not in protected]
        if not involved and not restored:
            involved = [m["target_path"] for m in state.get("migration_records") or []
                        if m.get("status") == "migrated" and m["target_path"] in text_files
                        and not is_test_path(m["target_path"])]
        items = []
        for rel in involved:
            src_rel = src_by_target.get(rel, "")
            src = p.source / src_rel if src_rel else None
            items.append({"target_path": rel, "source_path": src_rel,
                          "source": read_text(src, 60_000) if src and src.is_file() else "",
                          "current": read_text(p.target / rel, 60_000)})
        reason = state.get("circle_reason") or "repair is not converging"
        record = {"iteration": iteration, "kind": "remigration", "failures_addressed": [reason],
                  "files_changed": list(restored), "rejected_patches": [],
                  "notes": [f"re-migrated {len(items)} file(s): {', '.join(involved)}"]
                           + ([f"restored planned-unchanged file(s) from the source: {', '.join(restored)}"] if restored else [])}
        test_mods = list(state.get("test_modifications") or [])
        limitations = list(state.get("limitations") or [])
        batches = batch_by_size(items, self.settings.repair_whole_project_tokens * 4)
        arch = state.get("architecture_result") or {}
        index = 0
        while batches:
            batch = batches.pop(0)
            index += 1
            try:
                result = remigrate_files(
                    self.ctx.llm, migration_type=state["migration_type"], source_stack=state.get("source_stack", ""),
                    target_stack=state.get("target_stack", ""), contract=self._contract(state),
                    blueprint=arch.get("target_blueprint") or {}, files=batch, groups=run.get("groups") or [],
                    reason=reason, batch=index, batches=index + len(batches), splittable=len(batch) > 1,
                )
            except TokenBudgetExceeded:
                limitations.append("Token budget exhausted during re-migration.")
                break
            except LLMError as exc:
                if len(batch) > 1 and splittable(exc, {"splittable": True}):
                    # Too much for one answer: the same files in two smaller batches.
                    half = len(batch) // 2
                    batches[0:0] = [batch[:half], batch[half:]]
                    index -= 1
                    self.ctx.event("remigrate", f"batch of {len(batch)} files was too long for the model; "
                                                "sending it in 2 smaller batches", "warning")
                    continue
                record["notes"].append(f"re-migration batch {index} failed: {redact(str(exc), *self.ctx.secrets)[:300]}")
                continue
            self._apply_patches(result.patches, record, target_files, generated, test_mods, f"remigration#{iteration}",
                                protected=protected)
        self.ctx.event("remigrate", f"iteration {iteration}: {reason}; changed {record['files_changed']}")
        return {"repair_iteration": iteration, "next_kind": "remigration", "remigrated": True, "circle_reason": "",
                "repair_iterations": list(state.get("repair_iterations") or []) + [record],
                "target_files": sorted(target_files), "test_modifications": test_mods, "limitations": limitations}

    def _restore_protected(self, state: MigrationState, protected: set[str]) -> list[str]:
        """Copy planned-unchanged files back from the source where repair changed them."""
        p = self.ctx.paths
        restored = []
        for record in state.get("migration_records") or []:
            rel = record.get("target_path")
            if rel not in protected or not record.get("source_path"):
                continue
            src, dest = p.source / record["source_path"], p.target / rel
            if src.is_file() and (not dest.is_file() or dest.read_bytes() != src.read_bytes()):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
                os.chmod(dest, stat.S_IWRITE | stat.S_IREAD)
                restored.append(rel)
        return restored

    # ------------------------------------------------------------------ 11. quality gate
    def _gate(self, state: MigrationState) -> tuple[list[dict], str, list[str]]:
        baseline = state.get("baseline_run") or {}
        run = state.get("target_run") or {}
        per_test = compare_tests(baseline, run, state.get("generated_tests") or [])
        extra = []
        if (
            run
            and run.get("build_ok")
            and not run.get("tests")
            and run.get("tests_executed")
            and not run.get("test_commands_ok")
        ):
            extra.append(
                "The target test command failed and produced no per-test results."
            )
        static = (run or {}).get("static") or {}
        if not static.get("ok", True):
            extra.append(
                f"Static check failed with {static.get('issue_count', 0)} issue(s); tests were not run."
            )
        gate = GateInput(
            build_ok=bool(run.get("build_ok")),
            tests_executed=bool(run.get("tests_executed")),
            junit_evidence=bool(run.get("junit_files")) and bool(run.get("tests")),
            test_commands_ok=bool(run.get("test_commands_ok", False)),
            baseline_available=bool(baseline.get("available")),
            per_test=per_test,
            rejected_commands=len(state.get("rejected_commands") or []),
            incomplete_commands=int(run.get("incomplete") or 0),
            extra_failures=extra,
        )
        result = evaluate(gate)
        reasons = list(result.reasons)
        note = self._llm_problem_note(state)
        if note and result.status != "PASSED":
            reasons.insert(0, note)  # the real cause comes first
        return [t.model_dump() for t in per_test], result.status, reasons

    def quality_gate(self, state: MigrationState) -> dict:
        """Deterministic PASSED / PARTIALLY_VERIFIED / FAILED decision."""
        per_test, status, reasons = self._gate(state)
        limitations = list(state.get("limitations") or [])
        run = state.get("target_run") or {}
        iteration = int(state.get("repair_iteration") or 0)
        note = self._llm_problem_note(state)
        if note:
            limitations.append(note)
        modified = self._modified_unchanged_files(state)
        if modified:
            limitations.append(
                f"{len(modified)} file(s) the plan marked unchanged (copy_unchanged) were modified by repair: "
                f"{', '.join(modified[:8])}. Review them against the original; reports describing them as "
                "unchanged no longer apply.")
        if run.get("failures"):
            if self.ctx.llm.unavailable_reason:
                pass  # explained by the note above
            elif iteration >= int(state.get("max_repair_iterations") or 0):
                limitations.append(
                    f"Repair budget exhausted after {iteration} iteration(s) with {len(run['failures'])} failure(s) remaining."
                )
            elif self.ctx.llm.budget_exhausted():
                limitations.append("Repair stopped: token budget exhausted.")
            elif not self.ctx.time_budget_left():
                limitations.append("Repair stopped: job time budget exhausted.")
            elif not any(
                c["category"] in REPAIRABLE_CATEGORIES
                for c in state.get("root_causes") or []
            ):
                limitations.append(
                    "Remaining failures were not classified as migration or generated-test defects, so no repair was attempted."
                )
        best = state.get("best") or {}
        iterations = state.get("iterations") or []
        if best and iterations and best.get("iteration") != iterations[-1]["iteration"]:
            limitations.append(
                f"The final result is the best snapshot (iteration {best['iteration']}); "
                f"later iterations scored lower and were rolled back."
            )
        if state.get("baseline_run", {}).get("available") is False:
            limitations.append(
                "Baseline unavailable: " + str(state["baseline_run"].get("reason", ""))
            )
        self.ctx.event("quality_gate", f"{status}: {' | '.join(reasons)[:500]}")
        return {
            "per_test": per_test,
            "quality": {"status": status, "reasons": reasons},
            "limitations": limitations,
        }

    # ------------------------------------------------------------------ 12. report & package
    def package(self, state: dict, status: str, reasons: list[str]) -> TestReport:
        """Write test_report.json, all Markdown reports, diff.patch, logs and manifest into the result ZIP."""
        p = self.ctx.paths
        finished = utcnow()
        llm = self.ctx.llm
        llm_notices = list(getattr(llm, "notices", []) or [])
        report = build_test_report(
            {**state, "limitations": [*(state.get("limitations") or []), *llm_notices]} if llm_notices else state,
            overall_status=status,
            reasons=reasons,
            token_usage=llm.usage.report(),
            finished_at=finished,
            models_used=getattr(llm, "models_used", None),
        )
        report.fix_suggestions = suggest_fixes(state, report)
        target_files = [
            f for f in state.get("target_files") or [] if (p.target / f).is_file()
        ]
        diff = (
            unified_diff_trees(p.source, p.target, target_files)
            if p.source.exists()
            else ""
        )
        deps = (
            manifest_dependency_diff(p.source, p.target)
            if p.source.exists() and p.target.exists()
            else []
        )
        reports = {
            "test_report.json": report_json(report),
            "test_report.md": render_test_report_md(report),
            "migration_report.md": render_migration_report_md(state, report),
            "architecture_comparison.md": render_architecture_md(state),
            "dependency_changes.md": render_dependency_md(state, deps),
            "unresolved_issues.md": render_unresolved_md(state, report),
            "diff.patch": diff,
        }
        if report.missing_tools:
            reports[MANUAL_GUIDE_NAME] = self._manual_guide(state, report)
        reports = {k: redact(v, *self.ctx.secrets) for k, v in reports.items()}
        meta = {
            "job_id": self.ctx.job_id,
            "generator": "agentic-migration-platform/1.0",
            "migration_type": state.get("migration_type", ""),
            "source_stack": report.source_stack,
            "target_stack": report.target_stack,
            "model": state.get("model", ""),
            "overall_status": status,
            "created_at": state.get("created_at", ""),
            "started_at": state.get("started_at", ""),
            "finished_at": finished,
            "source_files_sha256": (state.get("ingest_info") or {}).get("hashes", {}),
        }
        build_result_zip(
            out_zip=p.result_zip,
            target_dir=p.target,
            target_files=target_files,
            reports=reports,
            logs_dir=p.logs,
            manifest_meta=meta,
        )
        atomic_write_text(p.report_json, reports["test_report.json"])
        return report

    def _manual_guide(self, state: dict, report: TestReport) -> str:
        """How to build and test the code by hand, for when a tool it needs is missing on the server.
        Written by the model for this project; from the runbook alone if the model cannot answer."""
        try:
            guide = build_manual_guide(self.ctx.llm, state, self.ctx.paths.target, report.missing_tools)
            by_model = True
        except Exception as exc:  # noqa: BLE001 - incl. models unavailable: the run still finishes
            logger.warning("job %s: manual testing guide from the runbook only: %s", self.ctx.job_id, type(exc).__name__)
            guide, by_model = fallback_manual_guide(state, report), False
        self.ctx.event("report_and_package", f"manual testing guide written ({', '.join(report.missing_tools)} missing)")
        return render_manual_guide_md(guide, state, report, written_by_model=by_model)

    def report_and_package(self, state: MigrationState) -> dict:
        """Build the output ZIP and reports from the quality-gate decision."""
        quality = state.get("quality") or {}
        report = self.package(
            dict(state), quality.get("status", "FAILED"), quality.get("reasons", [])
        )
        self.ctx.event(
            "report_and_package",
            f"result.zip written; overall_status={report.overall_status}",
        )
        return {"finished_at": report.finished_at}

    def fail(self, state: MigrationState) -> dict:
        """Unrecoverable error: still produce a partial report and ZIP with whatever exists."""
        error = state.get("error") or "unknown error"
        try:
            per_test, _, gate_reasons = self._gate(state)
        except Exception:  # noqa: BLE001
            per_test, gate_reasons = [], []
        reasons = [f"Pipeline error: {error}"] + [
            r for r in gate_reasons if "Pipeline error" not in r
        ]
        merged = {
            **state,
            "per_test": per_test,
            "limitations": list(state.get("limitations") or [])
            + ["The pipeline stopped early; results are partial."],
        }
        try:
            report = self.package(merged, "FAILED", reasons)
            self.ctx.event("fail", "partial report and ZIP written", "error")
            return {
                "per_test": per_test,
                "quality": {"status": "FAILED", "reasons": reasons},
                "finished_at": report.finished_at,
                "limitations": merged["limitations"],
            }
        except Exception as exc:  # noqa: BLE001 - last resort
            msg = redact(
                f"packaging failed: {type(exc).__name__}: {exc}", *self.ctx.secrets
            )
            logger.error("job %s: %s", self.ctx.job_id, msg)
            self.ctx.store.update_status(self.ctx.job_id, add_error=msg)
            return {
                "quality": {"status": "FAILED", "reasons": reasons},
                "finished_at": utcnow(),
            }

    # ------------------------------------------------------------------ cleanup
    def cleanup(self) -> None:
        """Remove heavy scratch data (baseline copy, venvs, temp homes); keep source/target/logs/output."""
        p = self.ctx.paths
        remove_tree(p.baseline)
        remove_tree(p.target / VENV_DIR_NAME)
        remove_tree(p.target / REPORT_DIR)
        remove_tree(p.work / "snapshots")
        if p.work.exists():
            for child in p.work.iterdir():
                if child.name.startswith(".home-"):
                    remove_tree(child)
