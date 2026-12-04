# StackShift AI — Backend

An API-only service that migrates a software project with cooperating AI agents (Gemini), then **builds and tests it with real tools**. It repairs failures within a fixed budget and returns:

1. a ZIP with the migrated project, and
2. a test/validation report.

Migration type is free text, for example "Flask 2.x to FastAPI", "Java 8 → 21" or "Python 2.7 → 3.12". Gemini does the contextual reasoning. Deterministic tools do all execution. **Pass/fail always comes from real command output** (exit codes and JUnit XML), never from the model's opinion.

---

> ## ⚠️ Security warning: local mode is NOT isolated
>
> Uploaded projects are **untrusted code**, and this service *executes* their build and test commands (`pip install`, `pytest`, `npm test`, `mvn test`, …) **directly on the host** as subprocesses. There is no Docker or VM sandbox in v1.
>
> These mitigations are in place, but they are **not a security boundary**:
> - an executable allowlist
> - `shell=False` everywhere
> - a minimal environment (no host secrets, `HOME`/`TMP` redirected)
> - per-command timeouts with process-tree kill
> - `setrlimit` limits on Linux
> - a per-workspace venv
>
> A malicious `setup.py`, `conftest.py` or test can still read or modify anything the service user can reach, and can use the network.
>
> **Run this service only on a dedicated, disposable machine or VM**:
> - under an unprivileged user
> - with no credentials, SSH keys or cloud metadata access
> - with no access to internal networks
>
> Never expose it to untrusted users without adding authentication and a real sandbox (see *Extending*).

---

## How it works

```
POST zip+pdf ──► ingest ─► discovery ─► baseline ─► architecture ─► planning ─► migration ─► test_generation ─► build_and_test
                                                                                                                   │
                         ┌───────────── failures and budget left ──────────────────────────────────────────────────┤
                         ▼                                                                                         │ otherwise
                    root_cause ──(migration defects)──► repair ──► build_and_test (loop, bounded)                  ▼
                         └──(none repairable)────────────────────────────────────────────────────────────► quality_gate ─► report_and_package
                                                                                any error ──► fail (partial report + ZIP)
```

| Node | Deterministic part | LLM part (validated JSON) |
|---|---|---|
| ingest | Safe ZIP extraction to read-only `source/`, SHA-256 hashes, PDF text and chunks | Summary of long PDFs |
| discovery | Inventory: languages, manifests, entry points, tests | Confirms the stack; proposes a source runbook (allowlist-filtered) |
| baseline | Runs the source runbook on a copy and parses JUnit XML | — |
| architecture | — | Source and target blueprints, risks |
| planning | Normalises the plan: safe paths, all files covered, binaries copied unchanged, deps de-cycled | Task graph and target runbook |
| migration | Dependency levels, parallel within a level, writes into `target/` | One file per call, with only its context: blueprint, plan entry, tech-doc excerpts, dependency signatures |
| test_generation | Skipped if the project has tests; generated files are marked | New tests from source behaviour |
| build_and_test | Runs the target runbook (adds `--junitxml` to pytest automatically) | — |
| root_cause | Tests that also fail in the baseline are `source_defect` | Classifies the rest |
| repair | Rejects patches that remove tests or assertions, or add skip/xfail; records every test change | Full-file patches for `migration_defect` items |
| quality_gate | PASSED / PARTIALLY_VERIFIED / FAILED from evidence only | — |
| report_and_package | Reports, `diff.patch`, logs, manifest, ZIP | — |

After every node, the state is checkpointed to `data/jobs/{id}/state.json` and events are appended to `events.jsonl`.

### Quality gate

| Status | Meaning |
|---|---|
| `PASSED` | Build OK, a baseline exists, and every test passed in the target with JUnit evidence. At least one non-generated test ran, and no command was rejected, skipped or timed out. |
| `PARTIALLY_VERIFIED` | Everything that ran passed, but evidence is missing: no baseline, generated tests only, no per-test results, rejected or incomplete commands, or failures that already existed in the baseline. |
| `FAILED` | Setup/build failed, a test fails, errors or is missing in the target (when it didn't already fail in the baseline), or the pipeline crashed. |

## Setup

Requires Python 3.11+ plus whatever toolchains the projects you migrate need (`node`, `java`/`mvn`, `go`, …).

```bash
cd backend                       # run every command below from backend/
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt  # or: make install
cp .env.example .env             # optional, all settings have defaults (always read from backend/.env)
```

## Configuration (environment variables)

All settings use the `MIG_` prefix and can also be set in `.env`. See [.env.example](.env.example) for the full list.

| Variable | Default | Purpose |
|---|---|---|
| `MIG_DATA_DIR` | `data` | Job storage (`data/jobs/{job_id}/`). A relative path is resolved against `backend/`. Keep it short on Windows (see limitations). |
| `MIG_CORS_ORIGINS` | *(empty)* | Comma-separated browser origins allowed to call the API, for a frontend served from another origin. Not needed with the Vite dev proxy. |
| `MIG_MAX_ZIP_MB` / `MIG_MAX_PDF_MB` | 200 / 25 | Upload size limits (413 when exceeded) |
| `MIG_MAX_UNCOMPRESSED_MB` / `MIG_MAX_ZIP_ENTRIES` | 1024 / 20000 | Zip-bomb protection |
| `MIG_COMMAND_TIMEOUT_S` | 600 | Per-command timeout |
| `MIG_RLIMIT_CPU_S` / `MIG_RLIMIT_MEMORY_MB` / `MIG_RLIMIT_FSIZE_MB` | 1200 / 4096 / 1024 | Linux-only resource limits (0 disables) |
| `MIG_MAX_CONCURRENT_JOBS` | 2 | Background job workers |
| `MIG_MIGRATION_CONCURRENCY` | 4 | Parallel file migrations per dependency level |
| `MIG_DEFAULT_MAX_REPAIR_ITERATIONS` / `MIG_MAX_REPAIR_ITERATIONS_CAP` | 3 / 6 | Repair loop bounds |
| `MIG_FALLBACK_MODEL` | _(empty)_ | Fallback model for jobs that don't send `fallback_model`. If the primary model fails (quota, outage, unknown model) the job switches to it for the rest of the run. The submit form's optional `fallback_api_key` gives the fallback its own key (default: the primary key); with only a second key and no fallback model, the same model is retried on that key. Both keys stay in memory only. The switch is logged as a job event and listed in the report (`models_used`, limitations). |
| `MIG_TOKEN_BUDGET` | 3000000 | Per-job token budget (from Gemini usage metadata) |
| `MIG_JOB_TIME_BUDGET_S` | 14400 | Repair stops when the job exceeds this |
| `MIG_VENV_SYSTEM_SITE_PACKAGES` | false | Job venvs see the server's packages. For offline dev/tests only. |
| `MIG_VALIDATE_LLM_ON_SUBMIT` | true | Makes a tiny Gemini call before queuing |

The Gemini API key is **not** a server setting. It is sent with each job and handled as described under *Security properties*.

## Run

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8020     # or: make run
```

Interactive OpenAPI docs: http://127.0.0.1:8020/docs

A React UI for this API lives in [`../frontend`](../frontend/README.md).

## Workbench: database, sign-in and projects

With `LOCAL_DB_NAME` set in `backend/.env`, the server also serves the **workbench API** under `/api/...`, which the
frontend uses. The core pipeline above is unchanged. The workbench feeds it inputs from the database and stores
everything it produces back in the database.

**PostgreSQL schemas** (created and upgraded automatically on startup by Alembic; `alembic upgrade head` does the same by hand):

| Schema | Tables | Holds |
|---|---|---|
| `identity` | `users` | Accounts: email + bcrypt password and/or GitHub login |
| `settings` | `model_configurations`, `user_preferences` | Primary/secondary model per user, API key **Fernet-encrypted**; theme and editor preferences |
| `workspace` | `projects`, `project_assets` | Projects and their uploaded source ZIP / technical PDF (bytea) |
| `migration` | `runs`, `run_events`, `run_iterations`, `test_results`, `file_changes`, `run_reports`, `run_artifacts` | Every pipeline run: live status and agent events, build/test rounds, per-test outcome, every file before and after (for the diff), all reports and the result ZIP |

**How a run works**
1. `POST /api/projects/{id}/runs` decrypts the user's model key(s) into memory and registers them for redaction.
2. It copies the project's files into `data/jobs/<run id>/input/` and starts the **same** `run_job` used by `/api/v1/migrations`.
3. While the run executes, a job store mirrors status and events into `migration.runs` / `migration.run_events`.
4. When the core finishes, `app/workbench/persist.py` stores the report, the iterations, the per-test results, the file changes and `result.zip` in the database. Only then does the run show `completed`/`failed`.
5. The job folder is then deleted (`MIG_KEEP_JOB_FILES=true` keeps it).

Runs interrupted by a restart are closed on startup with whatever partial results exist.

**Endpoints** (Bearer token from `/api/auth/login`; full schema at `/docs`):

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `GET/PATCH /api/auth/me`, `POST /api/auth/change-password`, `GET /api/auth/providers`, `GET /api/auth/github/login` → GitHub → `/api/auth/github/callback` → frontend `/auth/callback#token=…` |
| Settings | `GET /api/settings/models`, `PUT/DELETE /api/settings/models/{primary,secondary}`, `POST /api/settings/models/{slot}/test`, `GET/PUT /api/settings/preferences` |
| Projects | `GET /api/projects`, `GET /api/projects/stats`, `POST /api/projects` (multipart: name, migration_type, …, `source_archive`, optional `technical_document`), `GET/PATCH/DELETE /api/projects/{id}`, `GET /api/projects/{id}/source-files[/content?path=]`, `GET /api/projects/{id}/assets/{kind}` |
| Runs | `POST/GET /api/projects/{id}/runs`, `GET /api/runs/{id}`, `/events?after=`, `/report`, `/documents/{name}`, `/iterations`, `/tests`, `/files`, `/files/content?path=`, `/download` |

**GitHub sign-in (optional)**
1. Create an OAuth app with the callback `<MIG_PUBLIC_API_URL>/api/auth/github/callback`.
2. Set `MIG_GITHUB_CLIENT_ID` and `MIG_GITHUB_CLIENT_SECRET`.

The login page shows "Continue with GitHub" only when both are set.

**Secrets**
- `MIG_JWT_SECRET` signs login tokens.
- `MIG_SECRETS_KEY` (a Fernet key) encrypts stored model API keys. Only the last 4 characters are ever returned.

Generate both as shown in [.env.example](.env.example) and keep `backend/.env` out of version control.

## API (curl examples)

Use `--form-string` for text fields so values starting with `@` or `<` are never read as files.

**Submit a job** (returns `202` with a `job_id`):

```bash
curl -s -X POST http://127.0.0.1:8020/api/v1/migrations \
  -F "project_zip=@my_project.zip;type=application/zip" \
  -F "technical_document=@migration_guide.pdf;type=application/pdf" \
  --form-string "migration_type=Flask 2.x to FastAPI" \
  --form-string "source_stack=Python 3.8 / Flask 2.0" \
  --form-string "target_stack=Python 3.12 / FastAPI 0.115" \
  --form-string "gemini_model=gemini-2.5-pro" \
  --form-string "gemini_api_key=$GEMINI_API_KEY" \
  --form-string "max_repair_iterations=3"
# {"job_id":"3f2c…","status":"queued","links":{"self":"/api/v1/migrations/3f2c…","report":"…/report","download":"…/download"}}
```

**Status** (phase, progress %, recent events, errors):

```bash
curl -s http://127.0.0.1:8020/api/v1/migrations/$JOB_ID
```

**Report** (JSON; `409` until the job is finished):

```bash
curl -s http://127.0.0.1:8020/api/v1/migrations/$JOB_ID/report
```

**Download** the result ZIP (`409` until the job is finished):

```bash
curl -s -o result.zip http://127.0.0.1:8020/api/v1/migrations/$JOB_ID/download
```

**Health:**

```bash
curl -s http://127.0.0.1:8020/health
```

**Error responses:**

| Code | When |
|---|---|
| 400 | Not a .zip/.pdf, invalid ZIP/PDF, empty upload, bad model name, or the Gemini key/model check failed |
| 413 | Upload too large |
| 422 | Missing fields, or `max_repair_iterations` outside 0–6 (submitted values are never echoed back) |
| 404 | Unknown job |
| 409 | Report or ZIP requested before the job finished |

**Job `status` values:**
- `completed`: the pipeline ran to the end. Check `overall_status`, which may still be `FAILED`.
- `failed`: the pipeline hit an unrecoverable error. A partial report and ZIP are still produced when possible.

## Output ZIP

```
migrated_project/            # only files written by migration/test generation/repair (no venvs, caches, build output)
reports/
  test_report.json           # machine-readable (schema: app/schemas.py::TestReport)
  test_report.md
  migration_report.md        # blueprints, plan, file-by-file changes and rationale, risks
  architecture_comparison.md
  dependency_changes.md      # deterministic manifest diff + model-planned changes
  unresolved_issues.md
  diff.patch                 # unified diff source → target
  logs/                      # baseline/ and target_iterN/ command logs (redacted)
manifest.json                # job metadata, SHA-256 of every file, source file hashes, model name (never the key)
```

`test_report.json` contains these fields:
- `job_id`, `migration_type`, `source_stack`, `target_stack`, `model`
- `overall_status`, `status_reasons`
- `baseline` {available, reason, totals}
- `target` {build_ok, totals}
- `per_test` [{name, baseline_result, target_result, generated}]
- `generated_tests`, `commands_executed` [{cmd, exit_code, duration_s, phase, timed_out, log}]
- `rejected_commands`, `repair_iterations` [{iteration, failures_addressed, files_changed, rejected_patches}]
- `test_modifications`, `limitations`, `token_usage`
- `created_at`, `started_at`, `finished_at`

## Security properties

- **API key**
  - Held only in the job's in-memory `GeminiClient`; the reference is dropped when the job ends.
  - Never written to job JSON, state, events, logs, reports or the ZIP, and never passed to subprocesses.
  - A process-wide secret registry redacts it from exception text, log records, every stored JSON file and, byte by byte, from every ZIP entry.
  - Tests: `tests/unit/test_api_key_leak.py`.
- **ZIP extraction**
  - The whole archive is rejected for `..`, absolute or drive paths, symlinks, encrypted entries, too many entries, or too many bytes. Bytes are counted while streaming, not taken from headers.
  - `.git`, `node_modules`, `__pycache__`, venvs and build output are skipped.
  - A single wrapper folder is stripped.
- **Execution**
  - `shlex` parsing, `shell=False`, and an allowlist checked on `argv[0]`: python, python3, pip, pytest, node, npm, npx, yarn, pnpm, java, javac, mvn, gradle, ./gradlew, ./mvnw, go, dotnet, cargo, make.
  - Shell operators and substitutions are rejected, and every rejected command is recorded in the report.
  - Commands run with a minimal environment, `cwd` set to the workspace, a timeout with process-group or tree kill, and Linux rlimits.
  - Python projects get `.mig_venv`, first on `PATH`.
- **Prompt injection**
  - Repository files, the PDF and tool output appear only inside `<untrusted_data>` blocks. Closing tags inside the data are neutralised.
  - The system prompt tells the model to ignore instructions found inside those blocks.
  - Model output is never trusted for decisions:
    - paths are validated
    - commands are allowlist-filtered
    - test patches are integrity-checked
    - the quality gate ignores the model entirely
- **Source immutability**
  - The source is extracted once to `work/source/`, and its files are made read-only.
  - Builds run on a copy (`work/baseline/`), and all changes go to `work/target/`.

## Tests

```bash
pytest                       # unit + offline e2e (FakeLLMClient), ~2.5 min
pytest tests/unit            # fast unit tests
GEMINI_API_KEY=… GEMINI_MODEL=gemini-2.5-flash pytest tests/e2e/test_real_gemini.py -s   # optional, real Gemini
```

**What the tests cover:**
- **ZIP safety:** traversal, absolute paths, symlinks, zip bombs, entry limits.
- **Executor:** allowlist and shell operators refused, minimal environment hides host secrets, timeout kills the process, venv creation and failed-venv cleanup.
- **Parsers and quality gate:** JUnit parsing, the quality-gate decision table, plan normalisation, test-patch integrity, root-cause baseline override, prompt-delimiter escaping, redaction.
- **API:** file-type, size and form validation; fail-fast credential check; 404/409; traversal ZIP → failed job with partial report; read-only source.
- **API key:** never on disk or in the ZIP, including when an SDK error message contains it.
- **Offline e2e** through the real routes. The sample Flask app's baseline tests and the migrated FastAPI tests really run with pytest.
  - happy path → `PASSED`
  - unfixable defect → the repair loop stops at the limit with `FAILED`, and the attempt to weaken a test is rejected
  - fixable defect → repaired → `PASSED`
  - missing baseline interpreter → `PARTIALLY_VERIFIED`
  - generated tests only → `PARTIALLY_VERIFIED`

The offline e2e tests need `flask`, `fastapi`, `httpx` and `pytest` installed in the interpreter that runs the tests. They set `MIG_VENV_SYSTEM_SITE_PACKAGES=true`, so job venvs reuse those packages without network access.

The Express sample (`tests/e2e/test_express_fake.py`, Express 4 → 5 with Jest) needs Node.js/npm and access to the npm registry. It is skipped when Node.js is not installed.

## Repair loop and checks

Every build/test iteration runs:
1. setup;
2. the **static check**, which skips the tests when it finds anything (cheaper to repair first):
   - **Python:** syntax and undefined names (pyflakes, no execution), then the **contract checker** (AST: definitions, signatures, call sites), then an import of the per-project entry point.
   - **Other languages:** the runbook's `static_check` compile/typecheck commands (proposed per project), then an **LLM contract check**.
3. build and tests. pytest gets `--junitxml`; Jest gets `--json --outputFile`. Both are added automatically.

**Shared contract.** Planning produces a generic shared contract: `entry_point` plus a list of `{kind, name, file, signature, usage_rule}` items. It is binding in every migration, repair and re-migration prompt.

**Snapshots and rollback.** After each run, `target/` is snapshotted with its score. A run that scores lower is rolled back, so the ZIP always holds the best snapshot.

**How repair works:**
- Failures are grouped by error message.
- Projects under `MIG_REPAIR_WHOLE_PROJECT_TOKENS` (default 60k) are repaired with the whole project in view, and one response can change several files.
- If a fixed error comes back, or the pass count stops improving for 2 iterations, the involved files are re-migrated once.

`test_report.json` → `iterations[]` holds the score and tokens of every iteration.

**Generated tests are not trusted over the original code:**
- Root cause may classify a failure as `test_defect` (the test is wrong, the code is right) only when every affected test was generated. Original tests are never blamed: that label is downgraded to `migration_defect`.
- For a `test_defect`, repair corrects the generated test (test count and assertion count are still checked), not the product code.
- Files the plan copied unchanged (`copy_unchanged`) cannot be patched when only generated tests fail; such patches are rejected and recorded. Re-migration restores those files from the source.

## Known limitations

- **Gemini free tier:** a full job for a small project takes roughly 20–30 model calls, and some free-tier models allow only 20 requests per day. 503/429 retries also count. A 429 whose retry delay is longer than 2 minutes (a daily quota) fails immediately instead of retrying.
- **Contract checker coverage:** checks are deterministic for Python `function`, `class`, `config`, `constant` and `module` items only. `route`/`other` items, and all items in other languages, are checked by the LLM contract check, which can miss problems or report false ones.

- **No isolation in local mode** (see the warning above). There is no network restriction for executed commands.
- **Windows path length:** venv creation (`ensurepip`) fails when the workspace path is long, because of the 260-character `MAX_PATH` limit. Keep `MIG_DATA_DIR` short (for example `C:\mig`) or enable Win32 long paths. The log then contains a hint.
- **Resource limits (`setrlimit`) apply on Linux only.** On Windows and macOS, only timeouts and process-tree kill apply.
- **Per-test evidence:**
  - Automatic for pytest (`--junitxml` is injected), and for Maven/Gradle via their default report folders.
  - Other runners (Jest, Go, Cargo, .NET) only produce per-test results if the runbook writes JUnit XML to a path listed in `junit_globs`. Otherwise only exit codes are available, and the result is at best `PARTIALLY_VERIFIED`.
- **Baseline:** requires the source toolchain on the host (for example Python 2.7 for a Py2 project). If it's missing, the baseline is marked unavailable with the reason, never fabricated.
- **Model-dependent steps:**
  - The quality of the migration, root-cause classification and repair depends on the model.
  - Very large files are migrated in line-based chunks, which may need repair.
  - Long PDFs are summarised from the first 12 chunks; later chunks are used only through keyword retrieval.
- **Generated tests** come from the model's reading of the source behaviour. They are marked `generated` and never count as full verification.
- **Test-integrity checks are heuristic:** they count test cases, assertions and skip markers per file. Migrated test files are compared with the originals and differences are reported as limitations, not rejected, because harness changes are expected.
- **Job state is file-based.**
  - Jobs that were running when the server restarted are marked `failed`, because the API key is not persisted and they can't resume.
  - There is no retention or cleanup of old jobs. After packaging, only the baseline copy, venvs and temp homes are removed.
- **Out of scope for v1:** UI, auth and multi-user support, Docker sandbox, multi-repo migration, Git import, module-by-module upload.

## Extending

- **Sandboxing:** implement `app.tools.executor.Executor` (for example a `DockerExecutor`) and pass `executor_factory=` to `create_app`, or swap `local_executor_factory` in `app/jobs/runner.py`.
- **Other LLMs:** implement `app.llm.base.LLMClient._generate` and `validate_credentials`, then pass `llm_factory=` to `create_app`.
- **Prompts:** edit `app/prompts/*.md`. There is one template per agent, plus `system.md` with the shared security rules.

## Project structure

```
app/
  main.py                FastAPI app factory and routes
  config.py              pydantic-settings (MIG_* env vars)
  schemas.py             API, agent artifact and report models
  security.py            secret registry, redaction, logging filter
  quality_gate.py        deterministic status decision
  reporting.py           JSON and Markdown reports
  jobs/store.py          file-based job store (status, events, checkpoints)
  jobs/runner.py         ThreadPoolExecutor runner, executor factory
  llm/base.py            LLMClient (validation, retries, token budget)
  llm/gemini.py          GeminiClient (google-genai, backoff)
  llm/fake.py            FakeLLMClient (canned responses)
  tools/                 zip_safe, pdf_text, inventory, executor, junit_parser, diffing, packager
  agents/                discovery, architecture, planning, migration, test_generation, root_cause, repair, doc_summary, common
  graph/                 state.py, nodes.py, build_graph.py
  prompts/*.md
tests/
  unit/                  safety, executor, parsers, gate, agents logic, API, key leakage
  e2e/                   offline Flask→FastAPI pipeline tests; optional real-Gemini test
  fixtures/sample_flask_app/
```
