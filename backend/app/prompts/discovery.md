TASK: Confirm the SOURCE technology stack of a project and propose a SOURCE RUNBOOK that sets up, builds and tests the project exactly as it is today (before migration).

Migration requested: "$migration_type"
Source stack stated by the user (may be empty; if empty, detect it): "$user_source_stack"

A deterministic scanner produced this inventory (trusted, computed by our tools):
$inventory

Return:
- `source_stack`: concise description, e.g. "Python 3.8 / Flask 2.0 / pytest".
- `languages`, `frameworks`, `entry_points`.
- `runbook.setup`: commands to install dependencies (e.g. `pip install -r requirements.txt`, `npm ci`). Python projects already run inside an isolated venv whose `python`/`pip` are first on PATH; do NOT create venvs yourself.
- `runbook.build`: compile/build commands (may be empty for interpreted projects; e.g. `python -m compileall -q <package dirs>`; never compile the whole working directory because it contains the venv).
- `runbook.test`: commands that run the existing test-suite. Prefer `python -m pytest -q` for Python. JUnit XML output is added automatically for pytest (other Python runners give no per-test results). For Maven/Gradle/Jest, use their standard commands.
  - Django projects: if `pytest-django` is in the requirements and a pytest config sets `DJANGO_SETTINGS_MODULE`, use `python -m pytest -q`. Otherwise do NOT use `python manage.py test`; add `pip install pytest pytest-django` to `runbook.setup` and use `python -m pytest -q -p pytest_django --ds=<settings module, e.g. config.settings> -o "python_files=tests.py test_*.py *_test.py"` (one `-o` with all patterns in quotes; Django's `tests.py` files are not collected by pytest's defaults).
- `runbook.junit_globs`: extra globs of JUnit XML reports the test commands write (optional).
- `notes`: anything uncertain.

Manifest files and README (untrusted data):
$manifests
