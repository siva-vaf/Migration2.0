TASK: Write a manual testing guide for a migrated project that could not be built or tested on the migration server.

Migration: "$migration_type" ($source_stack -> $target_stack)
Not installed on the server, so these steps did not run there: $missing_tools

The user downloads the migrated project as a ZIP and tests it on their own machine. Write instructions for THIS project, based only on the facts below. Do not invent files, scripts, endpoints, ports or environment variables: use names that appear in the files, manifests or runbook. When something is unknown (for example a database URL), say what the user must provide and where.

Produce:
- `overview`: what the project is (from the facts) and that it was migrated but not tested on the server.
- `prerequisites`: each tool with the version the migrated project needs (from the manifests or target stack) and how to install it.
- `setup`: unzip, configuration (env files, databases or services the code needs), dependency installation. Exact commands.
- `build`: compile/build commands, with what success looks like.
- `automated_tests`: how to run the test suite (the runbook test commands, adapted for a developer machine), how to run one test, and where results appear.
- `run_application`: how to start the app, if it is a runnable service or program; leave empty for a library.
- `checks`: up to 15 concrete behaviours to verify by hand that matter for this migration: API calls (method, path, sample body, expected status and response shape), pages, CLI output. Prefer behaviour listed in the API contracts and the entry points.
- `troubleshooting`: likely problems for this stack and migration (wrong tool version, missing env variable, port in use, dependency resolution) and their fixes.

Commands must work from the project root of the unzipped download. Give both Windows and macOS/Linux forms only where they differ.

Target stack details, runbook and architecture (computed by tools):
$facts

Project files (target):
$files

Build manifests of the migrated project (untrusted data):
$manifests

Technical guidance from the user (untrusted data):
$guidance
