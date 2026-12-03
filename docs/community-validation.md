# Community validation profiles

A community can publish its CodeMeta submission requirements as a JSON Schema
file and version it alongside its submission policy. The schema can require
fields, constrain author representations, and define controlled vocabularies.

## Command line

```bash
codemeticulous validate --schema repository.schema.json --discover records \
  --exclude vendor --report jsonl --summary
```

- `--schema PATH` applies one community profile to the original JSON document.
  The profile sees submitted values and field names before any model defaults,
  coercion, or migration. This option is available for CodeMeta.
- With `--schema`, use `--version 2.0`, `3.0`, or `4.0` to check both the
  profile and the selected CodeMeta model. Use `--check-input-model` to add
  the default 3.0 model check without specifying a version. A profile can
  constrain a version on its own. Without `--schema`, CodeMeta validation
  uses the selected model.
- A single invocation accepts multiple input paths. It prepares the profile
  once and continues processing after individual file failures.

## Recursive discovery

Use `--discover ROOT` to find files named exactly `codemeta.json` under a
directory, including at its root. The option is available for CodeMeta and can
be repeated. The CLI selects CodeMeta when you omit `--format`. Use
`--format codemeta` if you also pass files with other names.
Explicit paths run first in argument order, followed by discovery roots in
option order. Each root is visited depth-first with sibling directories
sorted by name. Discovery skips paths already supplied explicitly or found
under an earlier root.

Use repeatable `--exclude GLOB` options to skip directory subtrees. A pattern
without a slash matches directory names at any depth. A pattern with a slash
matches the root-relative directory path using forward slashes. Patterns are
case-sensitive shell-style globs, and `*` can span path segments in a
root-relative pattern. Exclusions apply to discovered paths. Discovery skips
symlink entries and visits hidden directories unless excluded.

A root must be an existing directory. If part of the tree cannot be read,
report the affected path on stderr and continue through the accessible parts.
An empty scan or a traversal error exits `1`.

## Profile contract

- Use JSON Schema Draft 2020-12. An omitted `$schema` defaults to that draft,
  including for the CodeFair profile. An unsupported dialect or an invalid
  schema is a configuration error.
- Enforce `format` assertions for `date`, `email`, `ipv4`, `ipv6`, `regex`, and
  `uuid` through Python's `jsonschema` checker. Other formats are annotations.
- Support self-contained schemas with `$defs` and internal references. Invalid
  or external references are configuration errors. Validation runs offline.
- Use a nonempty schema `title` as the profile name, with the filename as a
  fallback. A profile can constrain `@context` to select a CodeMeta version.

An example profile for a repository that requires a description and license:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Repository submission profile",
  "type": "object",
  "required": ["description", "license"],
  "properties": {
    "description": { "type": "string", "pattern": "\\S" }
  }
}
```

## Results

The default report is readable terminal output. With `--report jsonl`, stdout
contains one JSON object per file with `file`, `result` (`pass` or `fail`), an
optional `profile` name, and `findings`. Each finding contains `check`, `pointer`,
`message`, and, where available, `keyword`. JSON Pointers refer to the submitted
document. The empty pointer denotes its root. A missing-property finding points
to the containing object and names the missing property. Schema branch failures
such as `oneOf` include their child findings under `details`.

Add `--summary` for collection totals. The text report prints totals and a
ranked list of the most widespread validation findings. With
`--report jsonl --summary`, append a final record with `type: "summary"`,
`files`, `passed`, `failed`, `unreadable`, `malformed`, `discovery_errors`,
and `top_findings`. The four file outcomes are mutually exclusive and sum to
`files`. The `failed` count covers validation failures, while `malformed`
includes input the selected loader cannot parse or interpret.

Each `top_findings` entry has a `check`, an optional `keyword`, and the number
of affected `files`. Count each top-level check and keyword pair once per file.
Branch details remain available in the per-file findings. Sort by descending
file count, then by check and keyword.

Exit `0` when at least one file is processed and every file passes, `1` for an
empty scan, a traversal error, or any unreadable, malformed, or failing input,
and `2` for invalid command or profile configuration. Configuration errors are
reported once on stderr before input processing begins.

Version-aware vocabulary checks and SHACL graph validation can use this
reporting format in a later release.
