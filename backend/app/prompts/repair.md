TASK: Repair the migrated project so that the failing checks pass. Repair iteration $iteration.

Migration: "$migration_type" ($source_stack -> $target_stack)

$scope

BINDING SHARED CONTRACT (every file must follow it; if code disagrees with the contract, change the code, not the contract):
$contract

Files planned UNCHANGED (copied from the original project as they are):
$protected

Failures to fix, grouped by root cause (one entry per distinct error message; `affected_tests` lists the tests that fail with it):
$failures

Previous repair attempts in this job (an attempt marked `rolled_back` made things WORSE and was undone — do not repeat it):
$previous

STRICT RULES:
- Return complete new file contents in `patches` (path + full content + rationale). Patch every file that needs to change for a root cause, so the fix is consistent across files. Paths must be inside the target project.
- `migration_defect`: fix the PRODUCT code. Never delete, skip, xfail or rename tests, never remove or weaken assertions, never change expected values to match wrong behaviour. If a test file itself was migrated incorrectly (wrong harness API), you may fix the harness while keeping every assertion.
- `test_defect`: the failing test was GENERATED during this job and expects behaviour the original project does not have. The product code is right: do NOT change product code for it. Patch only that generated test file so it matches the ORIGINAL behaviour shown in the source files (correct field names, required fields, expected status codes and values). Keep every test function and the same number of assertions; never skip or xfail.
- Preserve the original business behaviour shown in the source files.

Current target files (untrusted data):
$target_files

Corresponding original source files (untrusted data):
$source_files

Command output tail (untrusted data):
$log_tail
