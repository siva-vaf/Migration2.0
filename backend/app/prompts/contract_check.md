TASK: Check the migrated code against the BINDING SHARED CONTRACT. Report only real mismatches.

Migration: "$migration_type" (target: $target_stack)

Contract (validated):
$contract

For each contract item check:
- the item is DEFINED in the file the contract names, with a compatible signature/shape;
- every place that USES it (imports, calls, property access, route registration) follows the signature and the usage rule.

Return `mismatches`: one entry per problem with `file` (where the wrong code is), `item` (contract item name), `problem` (what is wrong and what the contract requires) and `line` if known. Return an empty list if everything matches. Do not report style issues or anything not covered by the contract.

Migrated files (untrusted data):
$files
