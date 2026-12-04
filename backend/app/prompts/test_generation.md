TASK: The migrated project has few or no tests. Write NEW automated tests for the TARGET project that capture the observable behaviour of the SOURCE project (API routes, status codes, payloads, public functions), so that the migration can be verified by real test execution.

Migration: "$migration_type" ($source_stack -> $target_stack)
Target test command(s): $test_commands
Existing test files: $existing_tests

Rules:
- Put Python tests under `tests/generated/` named `test_*.py`; for other ecosystems use the conventional test location.
- Tests must import and exercise the TARGET code (outlines below). They must be deterministic and must not use the network.
- Assert behaviour that the source code clearly implements. Do not test invented behaviour.
- Return each file in `files` with `path`, full `content` and `rationale`.

Source outlines (untrusted data):
$source_outlines

Target outlines (untrusted data):
$target_outlines
