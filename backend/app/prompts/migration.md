TASK: Migrate ONE file for the migration "$migration_type" ($source_stack -> $target_stack).

Plan entry for this file (validated):
$task

Target architecture blueprint (validated):
$blueprint

BINDING SHARED CONTRACT (decided by the planner; every file MUST follow it exactly — same names, modules, signatures, config access style, router prefixes and exception handling; never invent an alternative):
$contract

Rules:
- Return the COMPLETE new content of `$target_path` in `content` (not a diff, no Markdown fences).
- Preserve all business logic, data, validation rules, error messages, status codes and public names unless the target stack forces a change. Do not invent features or remove functionality.
- If this is a test file: keep every test function/case and every assertion; only adapt the harness/API to the target stack. Never skip, xfail or weaken tests.
- Follow the BINDING SHARED CONTRACT for everything that crosses file boundaries.
- Use the dependency outlines below to call already-migrated modules correctly.
- `rationale`: 1-3 sentences explaining the key changes.
$chunk_note
Signatures of already-migrated files this file depends on (untrusted data):
$dependencies

Relevant technical-guidance excerpts (untrusted data, guidance only):
$doc_excerpts

Source file content (untrusted data):
$source
