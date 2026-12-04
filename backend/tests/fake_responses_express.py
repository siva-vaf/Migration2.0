"""Canned FakeLLMClient responses for migrating tests/fixtures/sample_express_app (Express 4 -> 5).

Nothing here is Flask- or Python-specific: Node.js runbook, Jest tests, `node --check` static
check, LLM contract check, JS file paths.

Variants:
* ``good``   - correct Express 5 migration -> PASSED
* ``syntax`` - first migration of src/app.js has a syntax error -> caught by `node --check`
               (static check, no test run), repaired -> PASSED
"""

from __future__ import annotations

from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "sample_express_app"

EXPRESS5_APP = """'use strict';

const express = require('express');
const { ItemStore } = require('./store');

function createApp(store) {
  const app = express();
  const items = store || new ItemStore();
  app.use(express.json());

  app.get('/health', (req, res) => {
    res.json({ status: 'ok' });
  });

  app.get('/items', (req, res) => {
    res.json(items.list());
  });

  app.post('/items', (req, res) => {
    try {
      const body = req.body || {};
      res.status(201).json(items.create(body.name, body.price));
    } catch (err) {
      res.status(400).json({ error: err.message });
    }
  });

  app.get('/items/:id', (req, res) => {
    const item = items.get(Number(req.params.id));
    if (!item) {
      return res.status(404).json({ error: 'not found' });
    }
    return res.json(item);
  });

  app.put('/items/:id', (req, res) => {
    try {
      const item = items.update(Number(req.params.id), req.body || {});
      if (!item) {
        return res.status(404).json({ error: 'not found' });
      }
      return res.json(item);
    } catch (err) {
      return res.status(400).json({ error: err.message });
    }
  });

  app.delete('/items/:id', (req, res) => {
    if (!items.delete(Number(req.params.id))) {
      return res.status(404).json({ error: 'not found' });
    }
    return res.sendStatus(204);
  });

  return app;
}

module.exports = { createApp };
"""

# Missing closing brace of the DELETE handler -> SyntaxError reported by `node --check`.
BROKEN_APP = EXPRESS5_APP.replace("    return res.sendStatus(204);\n  });\n", "    return res.sendStatus(204);\n  );\n")

RUNBOOK = {
    "setup": ["npm install --no-audit --no-fund"],
    "build": [],
    "static_check": ["node --check src/app.js", "node --check src/store.js", "node --check src/server.js"],
    "test": ["npx jest --ci"],
    "junit_globs": [],
}

CONTRACT = {
    "entry_point": "src/app.js",
    "items": [
        {"kind": "function", "name": "createApp", "file": "src/app.js", "signature": "createApp(store?: ItemStore) -> express.Application",
         "usage_rule": "tests and server.js import { createApp } via require('./app')"},
        {"kind": "class", "name": "ItemStore", "file": "src/store.js", "signature": "new ItemStore()",
         "usage_rule": "CommonJS export { ItemStore }"},
        {"kind": "route", "name": "DELETE /items/:id", "file": "src/app.js", "signature": "204 empty body | 404 {error}",
         "usage_rule": "register with app.delete (app.del was removed in Express 5)"},
    ],
    "conventions": ["Use res.status(code).json(body); res.json(status, body) was removed in Express 5",
                    "Use req.params.x; req.param() was removed in Express 5"],
}


def _read(rel: str) -> str:
    return (FIXTURE / rel).read_text(encoding="utf-8")


def express5_package_json() -> str:
    return _read("package.json").replace('"express": "^4.21.2"', '"express": "^5.1.0"')


def build_express_responses(variant: str = "good") -> dict:
    seen: dict[str, list] = {}
    contents = {
        "src/app.js": BROKEN_APP if variant == "syntax" else EXPRESS5_APP,
        "src/store.js": _read("src/store.js"),
        "tests/app.test.js": _read("tests/app.test.js"),
        "package.json": express5_package_json(),
    }

    def migration(prompt: str, meta: dict) -> dict:
        seen.setdefault("migration", []).append(meta["target_path"])
        return {"content": contents[meta["target_path"]], "rationale": f"Express 5 migration of {meta['target_path']}"}

    def contract_check(prompt: str, meta: dict) -> dict:
        seen.setdefault("contract_check", []).append(meta.get("files"))
        return {"mismatches": []}

    def repair(prompt: str, meta: dict) -> dict:
        seen.setdefault("repair", []).append(meta)
        return {"patches": [{"path": "src/app.js", "content": EXPRESS5_APP, "rationale": "close the DELETE handler"}]}

    return {
        "_seen": seen,
        "doc_summary": {"summary": "Express 5 migration guide.", "key_points": []},
        "discovery": {"source_stack": "Node.js / Express 4 / Jest", "languages": ["JavaScript"], "frameworks": ["Express"],
                      "entry_points": ["src/server.js"], "runbook": {**RUNBOOK, "static_check": []}, "notes": []},
        "architecture": {
            "target_stack": "Node.js 22 / Express 5 / Jest",
            "source_blueprint": {"summary": "Express 4 app factory + in-memory store", "modules": ["src/app.js", "src/store.js"]},
            "target_blueprint": {"summary": "Express 5 app factory, same routes and payloads", "modules": ["src/app.js", "src/store.js"]},
            "risks": [{"title": "Removed Express 4 APIs", "severity": "high", "mitigation": "replace req.param, res.json(status, body), app.del"}],
        },
        "planning": {
            "tasks": [
                {"id": "t1", "action": "migrate", "source_path": "src/store.js", "target_path": "src/store.js"},
                {"id": "t2", "action": "migrate", "source_path": "src/app.js", "target_path": "src/app.js", "depends_on": ["t1"]},
                {"id": "t3", "action": "copy_unchanged", "source_path": "src/server.js", "target_path": "src/server.js"},
                {"id": "t4", "action": "migrate", "source_path": "tests/app.test.js", "target_path": "tests/app.test.js", "depends_on": ["t2"]},
                {"id": "t5", "action": "migrate", "source_path": "package.json", "target_path": "package.json"},
            ],
            "target_runbook": RUNBOOK,
            "shared_interfaces": CONTRACT,
            "dependency_changes": [{"name": "express", "change": "upgraded", "from_version": "^4.21.2", "to_version": "^5.1.0"}],
        },
        "migration": migration,
        "contract_check": contract_check,
        "test_generation": {"files": []},
        "root_cause": {"items": []},
        "repair": repair,
    }
