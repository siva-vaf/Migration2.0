# StackShift AI — Application Flow

How StackShift AI takes an uploaded codebase, migrates it with an AI agent pipeline, verifies it by running tests, and hands back the result.

- **Frontend:** React 19 + Vite (`frontend/`), served on port **8030** in development.
- **Backend:** FastAPI + LangGraph (`backend/`), port **8020**, PostgreSQL for users, projects, runs and settings.
- **Model providers:** Anthropic, OpenAI, Google Gemini, Azure OpenAI, or the user's own OpenAI-compatible server (vLLM, Ollama, LM Studio …). Each user keeps a list of models (the "model vault") and picks one as primary and, optionally, one as fallback.

---

## 1. End-to-end overview

```mermaid
flowchart LR
    A[Sign in / Register] --> B[Settings → AI Models<br/>add models, pick primary + fallback]
    B --> C[New project<br/>name, migration, stacks,<br/>ZIP or GitHub repo + branch,<br/>optional PDF]
    C --> D[Start run<br/>model check]
    D --> E[Agent pipeline<br/>runs in the background]
    E --> F[Workbench<br/>Pipeline · Diff · Studio · Results]
    F --> G[Download migrated project<br/>and reports]
```

| Step | Where | What happens |
|---|---|---|
| 1. Sign in | Login / Register page | Email + password, or GitHub when it is configured on the server. New accounts are sent to Settings → AI Models. |
| 2. Configure models | Settings → AI Models | **Add model**: where it runs (cloud provider or your own server), provider, model id (Azure: deployment name), server URL / endpoint and API version where needed, API key, and a name. "Test connection" checks the fields before saving. Then choose any entry as the **Primary model** and another as the **Fallback model** (optional). The first model added becomes the primary; deleting the primary makes the fallback the primary. Keys are encrypted (Fernet) and never sent back to the browser — only a `••••abcd` hint. |
| 3. Create a project | Projects → + New project | Name, migration description (e.g. "Flask to FastAPI"), optional source/target stacks. **Codebase source:** upload the project **ZIP** (≤ 200 MB) or **connect GitHub** and pick a repository and branch. Either way, an optional technical **PDF** (≤ 25 MB) the agents follow. |
| 4. Start a run | New project step 2, or "Run again" in the workbench | Choose the model slot, "Fall back automatically" and repair rounds (0–6, default 3). |
| 5. Watch the run | Workbench → Pipeline | Each agent step with its status and duration, live. |
| 6. Review | Workbench → Results, Diff, Studio | Verdict, test results, how-to-fix suggestions, side-by-side diff of every file, original and migrated code. |
| 7. Take the result | Download | Migrated project ZIP plus reports (HTML report and PDF via print). |

**Importing from GitHub.** "Connect GitHub repository" sends the user through GitHub's OAuth page (scope `repo`, needed to read private repositories; the app never writes to them) and back to the wizard. The token is stored Fernet-encrypted in `identity.github_connections` and is used only by the backend. The wizard lists the account's repositories (search by name, owner or description) and their branches. When the project is created, the backend takes the branch's latest commit, downloads it as a ZIP and stores it like an upload; the project records the repository, branch and commit (shown in the project header). Disconnect removes the token and revokes it at GitHub; a token revoked on GitHub ends the connection the next time it is used. GitHub uses the same OAuth app as GitHub sign-in (`MIG_GITHUB_CLIENT_ID` / `MIG_GITHUB_CLIENT_SECRET`). Signing in with GitHub asks for the same access and stores the connection, so those users see their repositories straight away and the wizard opens on the GitHub source; accounts that signed in with GitHub before this existed connect once.

**Where uploads are stored.** The ZIP and PDF are saved in the database (`workspace.project_assets`), and a readable copy is written to `backend/data/projects/<project id>/` under the original file names. Both stay until the user deletes the project; then the rows and the folder are removed. At every server start the folder is checked against the database: missing copies are restored and folders of deleted projects are removed. During a run, a temporary working copy is also written to `backend/data/jobs/<run id>/`, which is deleted when the run's results are saved (set `MIG_KEEP_JOB_FILES=true` to keep it).

---

## 2. Starting a run (backend checks)

When a run is started (`POST /api/projects/{id}/runs`, `workbench/launcher.py`):

1. Refuses if a run of the same project is already in progress.
2. Requires the chosen model (primary or fallback, from the user's model roles) to be set.
3. If "Fall back automatically" is on and the other role is set, wraps both models in the fallback client (same model **and** same key counts as no fallback).
4. Validates the repair rounds (0 to the server cap, 6).
5. **Checks the model key** with a short request (30 s timeout). If it fails, the run is not created and the error is shown; the project still exists.
6. Creates the run (`queued`) and starts the pipeline in the background. The browser is sent to the Pipeline tab.

---

## 3. The agent pipeline

Defined in `backend/app/graph/build_graph.py`; each step is in `backend/app/graph/nodes.py`.

```mermaid
flowchart TD
    ingest --> discovery --> baseline --> architecture --> planning --> migration --> test_generation --> build_and_test
    build_and_test -- "failures and budget left" --> root_cause
    build_and_test -- "all passed or no budget" --> quality_gate
    root_cause -- "migration or test defect" --> repair
    root_cause -- "repairs going in circles (once)" --> remigrate
    root_cause -- "nothing repairable" --> quality_gate
    repair --> build_and_test
    remigrate --> build_and_test
    quality_gate --> report_and_package --> done([Done])
    any["any step errors"] -.-> fail --> done
```

| # | Step | Uses AI? | What it does |
|---|---|---|---|
| 1 | **ingest** | Only for long PDFs | Safely extracts the ZIP (read-only copy of the source), hashes files, extracts the PDF text and summarises long documents. |
| 2 | **discovery** | Yes | Builds a file inventory, then confirms the source stack and writes a **runbook** (setup, build, test commands). |
| 3 | **baseline** | No | Runs the **original** project's tests on a writable copy, to know what worked before migrating. Never invents results. |
| 4 | **architecture** | Yes | Describes source and target architecture and the risks, guided by the PDF. |
| 5 | **planning** | Yes | Task graph of files to migrate, the target runbook and a **shared contract** (function signatures, routes, config) every file must follow. |
| 6 | **migration** | Yes | Rewrites the files, leaf modules first, several at a time within a level. |
| 7 | **test_generation** | Yes | If the project has too few tests, writes new tests that capture the original behaviour (deterministic, no network). |
| 8 | **build_and_test** | Partly | Installs dependencies, runs static checks and the target tests, scores the result, keeps a snapshot and **rolls back** if the score got worse. Non-Python targets also get an AI contract check. |
| 9 | **root_cause** | Yes | Groups the failures and classifies them: `migration_defect`, `test_defect`, `environment`, … Detects when repairs go in circles. |
| 10 | **repair** | Yes | Patches the code (or a generated test) for repairable failures, then tests again. |
| 11 | **remigrate** | Yes | One time only: re-migrates the involved files from scratch when repairs go in circles. |
| 12 | **quality_gate** | No | Decides the verdict from test evidence only (see §5). |
| 13 | **report_and_package** | No | Writes the reports and the result ZIP. |
| — | **fail** | No | Any unrecoverable error: still writes a partial report and ZIP with whatever was produced. |

**The repair loop stops** when every test passes, the repair rounds are used up, the token budget (3 M tokens) or the time budget (4 h) runs out, or the remaining failures are not repairable (for example `environment` problems such as a missing tool or database).

---

## 4. How testing works

- Tests run on the **machine that runs the backend**, as normal processes (`tools/executor.py`). It is not a container sandbox.
- Python projects get a fresh virtual environment per run, created from **the backend's own Python** (currently 3.11.9). The target version written in the project (e.g. "Python 3.13") is not installed or switched to — a "Passed" proves the code works on the backend's Python version.
- Only allow-listed tools can be run (`python`, `pip`, `pytest`, `node`, `npm`, `java`, `mvn`, `gradle`, `go`, `dotnet`, `cargo`, `make`, …), without a shell, with timeouts, and with a minimal environment (no host secrets or database credentials are passed in).
- **No database is created.** Tests that use SQLite or in-memory data work; tests that need a real database server fail with a connection error, which is classified as `environment` and not repaired.
- **Missing tools** (e.g. no Java installed for a Java project): the commands fail with "not found". The code is still migrated, but it cannot be verified, so the run cannot be marked Passed. The Pipeline and Results tabs then show a bold notice, for example **"Java (JDK) and Maven are not available on the server. Download the code to your machine and test it manually."**, with a download button. The same line is in the reports (`missing_tools` in `test_report.json`).
  The AI also writes **`manual_testing_guide.md`** for that project, from its files, build manifests, runbook and technical document: prerequisites with versions, setup, build, running the tests, starting the app, behaviour to check by hand (requests and expected results) and troubleshooting. The notice has a **Download testing guide** button, and the guide is the first document in Results and in the result ZIP. If the model cannot answer, a shorter guide is built from the runbook.

---

## 5. The verdict (quality gate)

Decided by fixed rules in `backend/app/quality_gate.py`, never by the AI:

| Verdict | When |
|---|---|
| **Passed** | Build succeeded and every test passed with real execution evidence (JUnit results), with a baseline to compare against. |
| **Partially verified** | What ran passed, but evidence is incomplete: no baseline, only generated tests ran, a tool was missing, a command timed out or was rejected, tests skipped in the target. |
| **Failed** | Setup/build failed, a test fails in the target that did not fail in the original, or the pipeline stopped with an error. |

In every case the migrated code is kept and can be downloaded. Failed or Partially verified means "converted, but not proven to work" — the reports list the reasons and how to fix them.

---

## 6. Primary and fallback model

### Model vault

| Where it runs | Provider | Needs |
| --- | --- | --- |
| Cloud | Anthropic | model id, API key (`anthropic` SDK, structured output) |
| Cloud | OpenAI | model id, API key |
| Cloud | Google Gemini | model id, API key |
| Cloud | Azure OpenAI | endpoint, deployment name, API key, API version (default 2024-10-21) |
| Your own server | OpenAI-compatible (vLLM, Ollama, LM Studio …) | server URL, model name; API key optional |

**Model catalog (master list).** Users cannot type a model id: the Model field lists the active entries of `settings.model_catalog` for the chosen provider (`GET /api/settings/model-catalog`, read-only). There is no API to change the catalog: new models are added directly in the table, for example

```sql
-- provider: gemini | openai | anthropic | azure_openai | openai_compatible
INSERT INTO settings.model_catalog (id, provider, model, label, description, sort_order)
VALUES (gen_random_uuid(), 'openai', 'gpt-4.1', 'GPT-4.1', 'General purpose', 10);

-- hide a model from the list (models users already added keep working)
UPDATE settings.model_catalog SET is_active = false WHERE provider = 'openai' AND model = 'gpt-4o';
```

`model` is the id sent to the provider (Azure: the deployment name; own server: the name the server serves). The list is read on every page load, so no restart is needed.

Deleted or inactive entries disappear from the list, but models users already added keep working (they store the model id). A self-hosted model is listed like any other: add a row with provider `openai_compatible` and the model name your server serves. For Azure the catalog lists deployment names.

Users enter their own server's URL (and an API key only if the server needs one) in the add dialog; nothing about it is set in `backend/.env`. Tables: `settings.model_configurations` (one row per entry) and `settings.model_roles` (primary_id, fallback_id per user).

```mermaid
flowchart LR
    P[Migration pipeline] --> M1[Primary model] --> R[Pipeline response]
    M1 -- "quota, rate limit, server or network error after retries, unknown model" --> M2[Fallback model] --> R
```

- Every AI call goes to the primary model first.
- On a model error that outlasts the retries, the call is repeated on the fallback model, and **the rest of the run stays on the fallback** (no switching back and forth).
- Invalid model output (bad JSON) and the token budget never trigger a switch.
- Needs a configured fallback model and "Fall back automatically" switched on when the run starts. Starting a run on the fallback slot makes the primary its backup.

### When every model is out: pause and resume

```mermaid
flowchart LR
    N[Node running] -- "primary and fallback unavailable" --> P[Run paused<br/>checkpoint kept]
    P -- "Resume (models checked first)" --> N2[Same node again<br/>saved answers reused] --> C[Rest of the graph]
    P -- "Stop" --> F[fail node<br/>partial report + ZIP]
```

- **Pauses on:** quota or rate limit, provider outage (5xx), timeout, network failure, or a rejected key, when it hits the primary and the fallback (or the only model). Other model errors (bad request, invalid JSON, token budget) keep their old behaviour.
- **Too long is not "out":** when the model does not finish a request (timeout, Gemini 504 DEADLINE_EXCEEDED) or its answer is cut off at the output limit, the migration step splits that part of the file in two and sends both halves, down to about 3 000 characters; re-migration splits its batch of files the same way. The fallback model is not switched to for this, and the run log says which part was split. Only a small part that still does not finish counts as "model out". Files are sent in parts of at most 30 000 characters (`MIG_MAX_FILE_CHARS_PER_CALL`), and the outlines of a file's dependencies are capped at 16 000 characters.
- **Shown on the Pipeline tab:** a compact bar: the step it stopped at and, in its corner, when a model is expected back (Gemini's `retryDelay`, an HTTP `Retry-After`), counting down; each model's reason under **Details**. While paused the server asks the models again every 15 minutes (one tiny request; open tabs share it) and updates the times, or shows "Available now". Dashboard: "Paused · model back 3:45 PM". A paused run blocks a new run of the project.
- **Resume** checks the user's *current* primary and fallback model first (still out: the run stays paused, times refreshed). Then LangGraph continues from the checkpoint: the unfinished node runs again, and the model answers it already received before the pause are taken from the answer journal instead of asking (and paying) again.
- **Stop** ends the run through the `fail` node: partial report and ZIP, status Failed.
- **Server restart:** a run that was in progress becomes paused ("the server restarted") and can be resumed.

**Where the run's memory lives**

| What | Where | Lifetime |
| --- | --- | --- |
| Graph state (all agent results so far) + which node is next | `data/jobs/<run>/checkpoint.json` (LangGraph checkpoint, only the latest one kept) | until the run finishes or is stopped |
| Model answers of the node that was running | `data/jobs/<run>/llm_journal.jsonl` (cleared when the next node starts) | same |
| Workspace: source, migrated code, venvs, snapshots of the best iteration | `data/jobs/<run>/work/` | same |
| Status, pause reason, model return times | `status.json` and `migration.runs.status / pause` | always |
| API keys | never written to the run; decrypted again from `settings.model_configurations` on resume | memory only |

When the run finishes, the results move to the database and the job folder (checkpoint, journal, workspace) is deleted. Deleting a project also deletes the folder of its paused run.

---

## 7. What the user gets

Shown in **Workbench → Results** and included in the downloadable ZIP:

| File | Content |
|---|---|
| `migration_report.md` | Summary, result and "How to fix" |
| `unresolved_issues.md` | Remaining problems with suggested fixes |
| `manual_testing_guide.md` | Only when a tool is missing on the server: how to build and test this project by hand |
| `test_report.md` / `test_report.json` | Per-test results: original vs migrated |
| `architecture_comparison.md` | Source vs target architecture |
| `dependency_changes.md` | Dependency changes |
| `diff.patch` | Full code diff |
| logs | Command logs of setup, build and tests |

The Results tab can also export one self-contained **HTML report** or print it to **PDF**.

**Workbench tabs**

- **Studio** — browse the original and migrated files with syntax highlighting.
- **Pipeline** — the agents and the execution flow of the run.
- **Diff** — every file side by side (All files / Changed), unchanged files shown in full.
- **Results** — verdict, tests, fix suggestions, reports and downloads.

---

## 8. Security notes

- API keys are encrypted at rest, never returned to the browser, redacted from logs, errors and reports, and kept out of browser storage.
- Uploaded ZIPs are extracted safely (no path traversal); the original source stays read-only.
- Each user sees only their own projects, uploads and runs (checked by the backend on every request). The copies in `backend/data/projects/` are plain files on the server: anyone with access to the server's disk can read them.
- Test commands are allow-listed and run without a shell, with timeouts and no host secrets. This is **not** an isolation boundary: only run code you trust on the backend machine.

---

## 9. Known limits

- Own-server models: the backend calls the URL the user enters, so it must be able to reach that host (and any user can make the backend call a host on its network — keep the app on a trusted network).
- Claude models need the `anthropic` Python package on the backend (`pip install -r requirements.txt`).
- Tests run with the tools installed on the backend machine (its Python version, its Java, no database server).
- A container-based executor (`DockerExecutor`) is designed for but not implemented; it would allow testing on the exact target version with a database.
