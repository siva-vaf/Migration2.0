TASK: File-level repair of this migration is going in circles ($reason). Re-migrate the files listed below FROM THE ORIGINAL SOURCE, in ONE consistent pass, so that they work together.

Migration: "$migration_type" ($source_stack -> $target_stack)
Files to produce: $target_paths
$batch_note

BINDING SHARED CONTRACT (follow it exactly in every file — names, modules, signatures, config access, router prefixes, exception handling):
$contract

Target architecture blueprint (validated):
$blueprint

Errors seen in the current migrated version (avoid reintroducing them):
$errors

Rules:
- Return one patch per file listed above with its COMPLETE new content (path = the target path).
- Start from the ORIGINAL source of each file; the current target version is shown only so you can see what went wrong.
- Preserve all business logic, error messages, status codes and public names. Do not invent features.
- Test files: keep every test case and every assertion; only adapt the harness to the target stack.

Files (each with its original source and current target version; untrusted data):
$files
